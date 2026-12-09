"""Subscription backend: run UniHarness on your Claude plan through Claude Code, with no API key.

The Claude Agent SDK drives the Claude Code CLI that's bundled with it. The CLI signs in with your
Claude account (`claude login`, or a token from `claude setup-token`), so usage counts against your
subscription instead of a pay-per-use API bill.

How it fits the harness
- UniHarness's tools (python, materials, brain, learner model, plan…) become an in-process MCP server.
- Claude Code's own built-in tools (shell, file edits, web) are switched off; the tutor only gets ours.
- Each message is one SDK `query`, resuming the same Claude Code session, with a freshly built system
  prompt (so the brain context, phase and learner model are current every turn).
- Events are translated into the same UI events the API backend produces, so the web app and CLI
  don't know or care which backend is running.
"""

from __future__ import annotations

import asyncio
import json
import os
import queue
import threading
import traceback
from typing import TYPE_CHECKING, Any, Iterator

from .llm import Usage

if TYPE_CHECKING:
    from .agent import Agent

SERVER = "uh"  # MCP server name -> tools appear to the model as mcp__uh__<name>
_DONE = object()


def mcp_name(name: str) -> str:
    return f"mcp__{SERVER}__{name}"


def plain_name(name: str) -> str:
    p = f"mcp__{SERVER}__"
    return name[len(p) :] if name.startswith(p) else name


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
            if msg.subtype == "error_max_turns":
                self.emit({"type": "text", "text": "\n\n*(I hit my step limit for one message. Say “continue” to keep going.)*"})
            elif msg.is_error:
                detail = msg.result or "; ".join(map(str, msg.errors or [])) or msg.subtype
                self.emit({"type": "error", "message": explain_error(str(detail))})
                self.errored = True

    # --- tool execution ----------------------------------------------------
    def _claim_use(self, name: str, args: dict) -> dict:
        """Match an executing tool call to the tool_use block that announced it (same name + input)."""
        for i, u in enumerate(self.pending_uses):
            if u["name"] == name and u["input"] == args:
                return self.pending_uses.pop(i)
        for i, u in enumerate(self.pending_uses):
            if u["name"] == name:
                return self.pending_uses.pop(i)
        return {"id": f"local_{len(self.session.tool_meta)}", "name": name, "input": args}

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
            self.session.tool_meta[use["id"]] = {"summary": r.summary, "images": r.images, "card": r.card}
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


def explain_error(detail: str) -> str:
    low = detail.lower()
    if any(k in low for k in ("login", "authenticat", "401", "oauth", "credential", "not logged")):
        return (
            "Claude Code isn't signed in to your Claude account. In a terminal run `claude` and use /login "
            "(or `claude setup-token` and set CLAUDE_CODE_OAUTH_TOKEN), then try again.\n\nDetail: " + detail[:300]
        )
    if "rate" in low and "limit" in low or "usage limit" in low:
        return "You've hit your Claude plan's usage limit for now. It resets after a while; check claude.ai for when.\n\nDetail: " + detail[:300]
    return detail[:800]


def _run_async(coro_factory, events: "queue.Queue", already_reported=lambda: False) -> None:
    """Run an async SDK job on a private event loop in a worker thread, reporting crashes as events."""

    def work():
        try:
            asyncio.run(coro_factory())
        except Exception as e:  # CLI missing, auth failure, process crash…
            if not already_reported():
                traceback.print_exc()
                events.put({"type": "error", "message": explain_error(f"{type(e).__name__}: {e}")})
        finally:
            events.put(_DONE)

    threading.Thread(target=work, daemon=True).start()


class SubscriptionBackend:
    """Drop-in replacement for AnthropicLLM that runs on your Claude plan via Claude Code."""

    billing = "subscription"

    def __init__(self, model: str | None = None, brain_model: str | None = None, cli_path: str | None = None):
        self.model = model or "default"
        self._model_arg = model
        self.brain_model = brain_model
        self.cli_path = cli_path
        self.side_usage = Usage()

    def _base_options(self, **kw):
        import claude_agent_sdk as sdk

        opts = dict(
            tools=[],  # no built-in Claude Code tools (shell, edits, web): only UniHarness tools
            setting_sources=[],  # don't pull in your global CLAUDE.md / settings
            permission_mode="default",
        )
        if self.cli_path:
            opts["cli_path"] = self.cli_path
        opts.update(kw)
        return sdk.ClaudeAgentOptions(**opts)

    # -- the teaching loop --------------------------------------------------
    def run_turn(self, agent: "Agent", content: list[dict]) -> Iterator[dict]:
        import claude_agent_sdk as sdk

        events: queue.Queue = queue.Queue()
        rec = TurnRecorder(agent, events)
        tools = [
            sdk.SdkMcpTool(name=t.name, description=t.description, input_schema=t.schema, handler=rec.make_handler(t))
            for t in agent.tools.values()
        ]
        server = sdk.create_sdk_mcp_server(SERVER, tools=tools)
        system = "\n\n".join(b["text"] for b in agent.system_prompt())
        options = self._base_options(
            system_prompt=system,
            mcp_servers={SERVER: server},
            allowed_tools=[mcp_name(t.name) for t in agent.tools.values()],
            model=self._model_arg,
            max_turns=agent.cfg.max_steps,
            resume=agent.session.sdk_session_id,
            include_partial_messages=True,
            cwd=str(agent.cfg.data_dir),
        )

        async def prompt():
            yield {"type": "user", "message": {"role": "user", "content": content}, "parent_tool_use_id": None}

        async def main():
            async for msg in sdk.query(prompt=prompt(), options=options):
                rec.handle(msg)

        _run_async(main, events, lambda: rec.errored)
        while True:
            ev = events.get()
            if ev is _DONE:
                break
            yield ev
        rec._flush_results()

    # -- background jobs (brain extraction) ----------------------------------
    def structured(self, system: str, prompt: str, schema: dict) -> dict:
        import claude_agent_sdk as sdk

        result: dict = {}
        events: queue.Queue = queue.Queue()
        options = self._base_options(
            system_prompt=system,
            model=self.brain_model,
            max_turns=4,
            output_format={"type": "json_schema", "schema": schema},
        )

        async def main():
            async for msg in sdk.query(prompt=prompt, options=options):
                if isinstance(msg, sdk.ResultMessage):
                    if msg.structured_output:
                        result.update(msg.structured_output)
                    elif msg.result:
                        result.update(_json_from_text(msg.result))

        _run_async(main, events)
        while (ev := events.get()) is not _DONE:
            if ev.get("type") == "error":
                raise RuntimeError(ev["message"])
        return result

    def complete(self, prompt: str, max_tokens: int = 400) -> str:
        import claude_agent_sdk as sdk

        out: list[str] = []
        events: queue.Queue = queue.Queue()

        async def main():
            async for msg in sdk.query(prompt=prompt, options=self._base_options(model=self.brain_model, max_turns=1)):
                if isinstance(msg, sdk.ResultMessage) and msg.result:
                    out.append(msg.result)

        _run_async(main, events)
        while events.get() is not _DONE:
            pass
        return "".join(out).strip()


def _json_from_text(text: str) -> dict:
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b <= a:
        return {}
    try:
        return json.loads(text[a : b + 1])
    except json.JSONDecodeError:
        return {}


def check_login(cli_path: str | None = None) -> str | None:
    """Return a warning if an API key would override the subscription login."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "ANTHROPIC_API_KEY is set: Claude Code would bill that API key instead of your subscription."
    return None
