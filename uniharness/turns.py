"""Shared turn plumbing for agent backends that run their own tool loop (Claude Code, Codex, Gemini, …).

TurnRecorder executes UniHarness tools on the agent's behalf, emits UI events, and keeps the session
history in one canonical (Anthropic-style) format no matter which agent produced it, so you can switch
agents mid-course and the transcript, brain extraction and context still work.
"""

from __future__ import annotations

import asyncio
import json
import queue
from typing import TYPE_CHECKING, Any

from .llm import Usage

if TYPE_CHECKING:
    from .agent import Agent

SERVER = "uh"  # MCP server name -> tools appear to agents as e.g. mcp__uh__<name>


def plain_name(name: str) -> str:
    for p in (f"mcp__{SERVER}__", f"{SERVER}__", f"{SERVER}."):
        if name.startswith(p):
            return name[len(p):]
    return name


def to_mcp_content(content: Any) -> list[dict]:
    """ToolResult.content (str or Anthropic blocks) -> MCP content items."""
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    out = []
    for b in content:
        if b.get("type") == "text":
            out.append({"type": "text", "text": b["text"]})
        elif b.get("type") == "image":
            src = b["source"]
            out.append({"type": "image", "data": src["data"], "mimeType": src["media_type"]})
    return out or [{"type": "text", "text": ""}]


class TurnRecorder:
    """Turns SDK messages into UI events and Anthropic-format history for the session transcript."""

    def __init__(self, agent: "Agent", events: "queue.Queue"):
        self.agent = agent
        self.session = agent.session
        self.events = events
        self.pending_uses: list[dict] = []  # tool_use blocks announced but not yet executed
        self.pending_results: list[dict] = []  # tool_result blocks waiting to be recorded
        self.last_msg_id: str | None = None
        self.streamed_text = False
        self.errored = False  # an error was already shown for this turn
        self.last_usage: dict | None = None  # usage of the latest top-level request (= the current context size)
        self.last_model: str | None = None
        self.model_hint: str | None = None  # the model we asked for, if the messages don't name one

    def emit(self, ev: dict) -> None:
        self.events.put(ev)

    def _flush_results(self) -> None:
        if self.pending_results:
            self.session.messages.append({"role": "user", "content": self.pending_results})
            self.pending_results = []

    # --- SDK message handling ---------------------------------------------
    def handle(self, msg: Any) -> None:
        import claude_agent_sdk as sdk

        if isinstance(msg, sdk.StreamEvent):
            if msg.parent_tool_use_id:
                return
            ev = msg.event or {}
            if ev.get("type") == "content_block_delta" and ev.get("delta", {}).get("type") == "text_delta":
                self.streamed_text = True
                self.emit({"type": "text", "text": ev["delta"]["text"]})
        elif isinstance(msg, sdk.AssistantMessage):
            if msg.parent_tool_use_id or msg.error:
                return  # sub-agent chatter, or an API error the ResultMessage will report
            if msg.usage:  # per request, unlike the ResultMessage's turn total: the last one is the live context
                self.last_usage, self.last_model = dict(msg.usage), msg.model or self.last_model
            blocks = []
            for b in msg.content:
                if isinstance(b, sdk.TextBlock):
                    blocks.append({"type": "text", "text": b.text})
                    if not self.streamed_text:  # no partial events arrived: show the whole block
                        self.emit({"type": "text", "text": b.text})
                elif isinstance(b, sdk.ToolUseBlock):
                    use = {"type": "tool_use", "id": b.id, "name": plain_name(b.name), "input": b.input or {}}
                    blocks.append(use)
                    self.pending_uses.append(use)
            if not blocks:
                return
            same = msg.message_id and msg.message_id == self.last_msg_id
            if same and self.session.messages and self.session.messages[-1]["role"] == "assistant":
                self.session.messages[-1]["content"] += blocks
            else:
                self._flush_results()
                self.session.messages.append({"role": "assistant", "content": blocks})
            self.last_msg_id = msg.message_id
            self.streamed_text = False
        elif isinstance(msg, sdk.ResultMessage):
            self._flush_results()
            if msg.session_id:
                self.session.sdk_session_id = msg.session_id
            u = msg.usage or {}
            self.session.add_usage(
                Usage(
                    u.get("input_tokens", 0) or 0,
                    u.get("output_tokens", 0) or 0,
                    u.get("cache_read_input_tokens", 0) or 0,
                    u.get("cache_creation_input_tokens", 0) or 0,
                )
            )
            self._record_context(msg)
            if msg.subtype == "error_max_turns":
                self.emit({"type": "text", "text": "\n\n*(I hit my step limit for one message. Say “continue” to keep going.)*"})
            elif msg.is_error:
                detail = msg.result or "; ".join(map(str, msg.errors or [])) or msg.subtype
                self.emit({"type": "error", "message": explain_error(str(detail))})
                self.errored = True

    def _record_context(self, result) -> None:
        """Context after a Claude Code turn: the last request's prompt (input + cache read + cache write); the window
        from model_usage (the entry that read the most input, i.e. the main model rather than a helper)."""
        u = self.last_usage
        if not u:
            return
        used = sum(int(u.get(k, 0) or 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
        window, best = None, -1
        for name, mu in (getattr(result, "model_usage", None) or {}).items():
            mu = mu if isinstance(mu, dict) else getattr(mu, "__dict__", {})
            n = int(mu.get("inputTokens", 0) or 0)
            if n > best:
                best, window = n, mu.get("contextWindow") or None
        self.session.set_context(used, window, self.last_model or self.model_hint or "", False)

    # --- tool execution ----------------------------------------------------
    def _claim_use(self, name: str, args: dict) -> dict:
        """Match an executing tool call to the tool_use block that announced it (same name + input)."""
        for i, u in enumerate(self.pending_uses):
            if u["name"] == name and u["input"] == args:
                return self.pending_uses.pop(i)
        for i, u in enumerate(self.pending_uses):
            if u["name"] == name:
                return self.pending_uses.pop(i)
        use = {"type": "tool_use", "id": f"local_{len(self.session.tool_meta)}_{len(self.pending_results)}", "name": name, "input": args}
        self._record_unannounced(use)
        return use

    def add_text(self, text: str) -> None:
        """Text from agents that don't give us structured assistant messages (CLI streams)."""
        if not text:
            return
        self.emit({"type": "text", "text": text})
        msgs = self.session.messages
        if self.pending_results:
            self._flush_results()
        if msgs and msgs[-1]["role"] == "assistant":
            last = msgs[-1]["content"]
            if last and last[-1].get("type") == "text":
                last[-1]["text"] += text
            else:
                last.append({"type": "text", "text": text})
        else:
            msgs.append({"role": "assistant", "content": [{"type": "text", "text": text}]})

    def _record_unannounced(self, use: dict) -> None:
        """The agent called a tool we never saw announced (CLI agents): record the tool_use ourselves."""
        msgs = self.session.messages
        if self.pending_results:
            self._flush_results()
            msgs.append({"role": "assistant", "content": [use]})
        elif msgs and msgs[-1]["role"] == "assistant":
            msgs[-1]["content"].append(use)
        else:
            msgs.append({"role": "assistant", "content": [use]})

    def make_handler(self, tool):
        async def handler(args: dict) -> dict:
            use = self._claim_use(tool.name, args or {})
            self.emit(
                {
                    "type": "tool_start",
                    "id": use["id"],
                    "name": tool.name,
                    "label": tool.label or tool.name,
                    "secret": tool.secret,
                    "input": None if tool.secret else _preview(args or {}),
                }
            )
            r = await asyncio.to_thread(self.agent._run_tool, tool, use)
            self.session.tool_meta[use["id"]] = {"summary": r.summary, "images": r.images, "card": r.card, "question": r.question, "demo": r.demo}
            self.pending_results.append(
                {"type": "tool_result", "tool_use_id": use["id"], "content": r.content, **({"is_error": True} if r.is_error else {})}
            )
            self.emit(
                {
                    "type": "tool_end",
                    "id": use["id"],
                    "ok": not r.is_error,
                    "summary": r.summary,
                    "images": r.images,
                    "card": r.card,
                    "question": r.question,
                    "demo": r.demo,
                    "secret": tool.secret,
                }
            )
            if r.state_changed:
                self.emit(self.agent._state_event())
            return {"content": to_mcp_content(r.content), **({"is_error": True} if r.is_error else {})}

        return handler


def _preview(inp: dict) -> str:
    if "code" in inp:
        return inp["code"]
    s = json.dumps(inp, ensure_ascii=False, indent=1)
    return s if len(s) < 1500 else s[:1500] + "…"




def _preview(inp: dict) -> str:
    if "code" in inp:
        return inp["code"]
    s = json.dumps(inp, ensure_ascii=False, indent=1)
    return s if len(s) < 1500 else s[:1500] + "…"


def explain_error(detail: str, agent_name: str = "Claude Code", login_hint: str = "run `claude` and use /login (or `claude setup-token` and set CLAUDE_CODE_OAUTH_TOKEN)") -> str:
    import re

    low = detail.lower()
    if any(k in low for k in ("login", "authenticat", "401", "oauth", "credential", "not logged", "unauthorized", "sign in")) or re.search(r"\bauth\b", low):
        return f"{agent_name} isn't signed in. In a terminal, {login_hint}, then try again.\n\nDetail: " + detail[:300]
    if ("rate" in low and "limit" in low) or "usage limit" in low or "quota" in low:
        return "You've hit your plan's usage limit for now. It resets after a while.\n\nDetail: " + detail[:300]
    return detail[:800]


def claude_handover(session, content: list[dict]) -> tuple[str | None, list[dict]]:
    """Claude Code keeps its own copy of the conversation. Resume it only if it has seen every message so far; otherwise
    (another agent answered in between, or the conversation started elsewhere) start fresh with the whole history."""
    n_before = len(session.messages) - 1  # everything before the new user message
    if session.sdk_session_id and session.sdk_synced == n_before:
        return session.sdk_session_id, content
    hist = render_history(session) if n_before > 0 else ""
    if not hist:
        return None, content
    lead = {"type": "text", "text": "<conversation_so_far>\n" + hist + "\n</conversation_so_far>\n\n"
            "Continue this conversation seamlessly; the learner's new message follows."}
    return None, [lead] + list(content)


def render_history(session, max_chars: int = 24000) -> str:
    """Earlier conversation as plain text, for stateless agents that get the whole context each turn."""
    lines = []
    msgs = session.messages[:-1]  # the newest user message is sent separately
    for m in msgs:
        blocks = m["content"] if isinstance(m["content"], list) else [{"type": "text", "text": m["content"]}]
        if m["role"] == "user":
            if all(b.get("type") == "tool_result" for b in blocks):
                continue
            t = " ".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()
            att = sum(b.get("type") in ("image", "document") for b in blocks)
            lines.append(f"LEARNER: {t}" + (f" [+{att} attachment(s)]" if att else ""))
        else:
            parts = []
            for b in blocks:
                if b.get("type") == "text" and b["text"].strip():
                    parts.append(b["text"].strip())
                elif b.get("type") == "tool_use":
                    meta = session.tool_meta.get(b["id"], {})
                    parts.append(f"[used {b['name']}{': ' + meta['summary'] if meta.get('summary') else ''}]")
            if parts:
                lines.append("TUTOR: " + "\n".join(parts))
    text = "\n\n".join(lines)
    if len(text) > max_chars:
        text = "[…earlier conversation trimmed…]\n" + text[-max_chars:]
    return text
