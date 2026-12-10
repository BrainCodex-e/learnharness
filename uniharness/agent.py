"""The agent loop.

    user message
      -> build system prompt (doctrine + your profile + active course + learner model + active mode)
      -> model streams a reply, possibly asking for tools
      -> run the tools, append results, call the model again
      -> repeat until the model answers without tools (or the step cap is hit)

`Agent.send()` is a generator of UI events, so the web UI and the CLI consume the same loop.
"""

from __future__ import annotations

import copy
import json
import threading
import time
import traceback
from datetime import datetime
from typing import Any, Iterator

from .brain import Brain, extract_session, uncovered_session_text
from .memory import memory_for
from .plan import describe as describe_plan
from .plan import progress as plan_progress
from .config import Config
from .llm import LLM, TurnResult
from .profile import load_profile, render_profile
from .session import Session
from .skills import find_by_command, load_skills, skills_index
from .tools import Tool, ToolContext, ToolResult, all_tools
from .tools.learner import LearnerModel
from .tools.materials import Materials

Event = dict[str, Any]

HELP = """**Commands**
- `/course <name>`: switch course (`/courses` lists them)
- `/teach <topic>`, `/grill <topic>`, `/practice <topic>`, `/verify`, `/lecture <file>`, `/exam`, `/quick`, `/feynman <topic>`, `/stuck`, `/cheatsheet <topic>`, `/intuition <topic>`: switch mode (`/modes` lists all, including your own)
- `/normal`: leave the current mode
- `/park <thought>`: park a tangent for later
- `/break`: reset the focus timer
- `/done`: wrap up and save where you stopped
"""


class Agent:
    def __init__(self, cfg: Config, llm: LLM, session: Session | None = None, brain_llm=None):
        self.cfg = cfg
        cfg.ensure_dirs()
        self.llm = llm
        self.brain_llm = brain_llm or llm  # background knowledge extraction (can be a different agent)
        self.session = session or Session()
        self.learner = LearnerModel.shared(cfg.learner_path)
        self.brain = Brain.shared(cfg.brain_path)
        self.materials = Materials(cfg.courses_dir)
        self.memory = memory_for(cfg, self.brain, self.learner, self.materials)
        self.tools: dict[str, Tool] = {t.name: t for t in all_tools()}

    # ------------------------------------------------------------------ prompt
    def skills(self):
        return load_skills(self.cfg.builtin_skills_dir, self.cfg.user_skills_dir)

    def system_prompt(self) -> list[dict]:
        base = (self.cfg.prompts_dir / "base.md").read_text(encoding="utf-8")
        base += "\n\n" + (self.cfg.prompts_dir / "probe.md").read_text(encoding="utf-8")
        profile = render_profile(load_profile(self.cfg.profile_path))
        skills = self.skills()
        s = self.session

        # Stable part first (cached), dynamic part second.
        stable = base + "\n\n" + profile + "\n\n# Modes (skills) you can load\n" + skills_index(skills)

        dyn = [f"# Right now\nDate: {datetime.now().strftime('%A %Y-%m-%d %H:%M')}. Focus time this stretch: {s.focus_minutes()} min."]
        courses = self.materials.courses()
        if courses:
            dyn.append("Courses: " + ", ".join(f"{c['name']} ({c['slug']}, {c['files']} files)" for c in courses))
        else:
            dyn.append("The learner has no courses set up yet. If they mention one, offer to create it.")
        if s.course:
            meta = self.materials.meta(s.course)
            dyn.append(f"\n# Active course: {meta.get('name', s.course)}" + (f" — lecturer: {meta['lecturer']}" if meta.get("lecturer") else ""))
            conv = self.materials.conventions(s.course).strip()
            if conv:
                dyn.append("## Lecturer's conventions (these override textbook defaults)\n" + conv)
            files = self.materials.files(s.course)
            if files:
                dyn.append("## Files\n" + "\n".join(f"- {f}" for f in files[:80]))
            dyn.append("## Learner model\n" + self.learner.snapshot(s.course))
        else:
            due = self.learner.due()
            if due:
                dyn.append(f"{len(due)} concept(s) due for review across courses.")
        # Graph-RAG: pull what the brain already holds about what's being discussed.
        cur = (s.plan or {}).get("current")
        cur_title = next((n["title"] for n in (s.plan or {}).get("nodes", []) if n["id"] == cur), "")
        query = " ".join(filter(None, [self._last_user_text(), (s.plan or {}).get("goal", ""), cur_title, (s.assessment or {}).get("goal", "")]))
        if query.strip():
            ctx = self.memory.context_for(query, s.course)
            if ctx:
                dyn.append(
                    "# Memory: what's relevant to this, retrieved from their memory graph (all courses)\n"
                    "Use it: build on facts they hold, aim checks at shaky concepts and old misconceptions, refer back to past "
                    "lessons naturally (\"last time we…\"), bridge to other courses, and cite the sources.\n\n" + ctx
                )
        st = self.brain.stats()
        if st["nodes"]:
            dyn.append(f"Brain size: {st['nodes']} propositions, {st['chains']} chains, {st['cross_course']} shared across courses.")
        if s.phase == "probe":
            dyn.append(
                "# PHASE: PROBE\nYou are measuring, not teaching. Follow the probe doctrine. One question at a time. "
                "Finish with probe_done when you know where to start."
            )
        elif s.assessment:
            a = s.assessment
            strands = "; ".join(f"{x.get('concept')}={x.get('level')}" for x in a.get("strands") or [])
            dyn.append(
                f"# Assessment from the probe\nGoal: {a.get('goal')}\nStrands: {strands}\nFloor: {a.get('floor')}\n"
                f"Ceiling: {a.get('ceiling')}\nStart from: {a.get('start_from')}"
            )
        if s.plan:
            dyn.append("# The plan map (the learner sees it live)\n" + describe_plan(s.plan))
        elif s.course:
            ap = self.learner.course(s.course).get("active_plan")
            if ap and not ap.get("completed"):
                p = plan_progress(ap)
                dyn.append(
                    f"# Unfinished plan from an earlier session\nGoal: {ap['goal']} ({p['done']}/{p['total']} covered, last at "
                    f"{p['current_title'] or 'the start'}). If the learner wants to keep going on it, call plan_continue; "
                    "if they want something else, leave it."
                )
        if s.parked:
            dyn.append("# Parking lot\n" + "\n".join(f"{i + 1}. {p['text']}" for i, p in enumerate(s.parked)))
        open_p = {k: v for k, v in s.problems.items() if not v.get("revealed")}
        if open_p:
            dyn.append(
                "# Open problems (committed answers — never reveal before the learner has tried)\n"
                + "\n".join(f"- {k}: {v['summary']} → answer: {v['answer']}" for k, v in open_p.items())
            )
        if s.skill and s.skill in skills:
            dyn.append(f"# ACTIVE MODE: {s.skill}\nFollow these instructions for this mode:\n\n{skills[s.skill].body}")

        return [
            {"type": "text", "text": stable, "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": "\n\n".join(dyn)},
        ]

    # --------------------------------------------------------------- messages
    def _trimmed_messages(self) -> list[dict]:
        """Old tool outputs and images are the bulk of context; keep only recent ones in full."""
        msgs = copy.deepcopy(self.session.messages)
        tool_results = [
            (i, j) for i, m in enumerate(msgs) if m["role"] == "user" and isinstance(m["content"], list)
            for j, b in enumerate(m["content"]) if b.get("type") == "tool_result"
        ]
        for i, j in tool_results[: -self.cfg.keep_tool_results]:
            msgs[i]["content"][j]["content"] = "[older tool output trimmed]"
        # Drop images from user messages older than the last 4 user turns.
        user_idx = [i for i, m in enumerate(msgs) if m["role"] == "user"]
        for i in user_idx[:-4]:
            if isinstance(msgs[i]["content"], list):
                msgs[i]["content"] = [
                    {"type": "text", "text": "[image/document shown earlier]"} if b.get("type") in ("image", "document") else b
                    for b in msgs[i]["content"]
                ]
        return msgs

    # ----------------------------------------------------------- slash commands
    def _command(self, text: str) -> tuple[str | None, list[Event]]:
        """Handle /commands. Returns (text to send to the model or None, local events)."""
        cmd, _, rest = text[1:].partition(" ")
        cmd, rest = cmd.lower().strip(), rest.strip()
        s = self.session
        skills = self.skills()

        def say(msg: str) -> list[Event]:
            return [{"type": "text", "text": msg}, self._state_event()]

        if cmd in ("help", "?"):
            return None, say(HELP)
        if cmd == "modes":
            return None, say("**Modes**\n" + skills_index(skills))
        if cmd == "courses":
            cs = self.materials.courses()
            return None, say("\n".join(f"- **{c['name']}** (`{c['slug']}`, {c['files']} files)" for c in cs) or "No courses yet: `/course <name>` creates one.")
        if cmd == "course":
            if not rest:
                return None, say(f"Active course: `{s.course or 'none'}`")
            slug = self.materials.resolve(rest)
            if not slug:
                slug = self.materials.create(rest)
                s.course = slug
                return None, say(
                    f"Created **{rest}** and made it active.\n\nDrop lecture PDFs, homework and photos into "
                    f"`data/courses/{slug}/materials/` (or use the upload button), and jot your lecturer's notation in "
                    f"`conventions.md`."
                )
            s.course = slug
            return None, say(f"Switched to **{self.materials.meta(slug).get('name', slug)}**.")
        if cmd == "normal":
            s.skill = None
            s.phase = None
            return None, say("Back to normal mode.")
        if cmd == "park":
            if rest:
                s.parked.append({"text": rest, "t": datetime.now().strftime("%H:%M"), "done": False})
            return None, say("Parked 🅿️" if rest else "Usage: `/park <thought>`")
        if cmd == "break":
            s.focus_started_at = time.time()
            return None, say("Timer reset. Enjoy the break. Water, stretch, look at something far away. Type anything when you're back.")
        if cmd in ("done", "end", "bye"):
            return "I'm done for now. Please wrap up: save where we stopped (end_session) and tell me in two lines what we did and what's next.", []
        sk = find_by_command(skills, cmd)
        if sk:
            s.skill = sk.name
            if sk.probe:
                s.phase, s.assessment = "probe", None
            if s.title == "New session":
                s.title = f"{sk.name.replace('-', ' ').capitalize()}" + (f": {rest[:50]}" if rest else "")
            msg = f"[Switched to {sk.name} mode]" + (f" {rest}" if rest else " Start this mode: ask me what I want if it isn't clear.")
            return msg, [self._state_event()]
        return None, say(f"Unknown command `/{cmd}`. Type `/help`.")

    # -------------------------------------------------------------------- loop
    def send(self, text: str, attachments: list[dict] | None = None, answer: dict | None = None) -> Iterator[Event]:
        """Process one user message. Yields events:
        text {text} · tool_start {id,name,label,secret} · tool_end {id,ok,summary,images,secret}
        state {...} · error {message} · done {}
        """
        closed = False
        try:
            yield from self._send(text, attachments or [], answer)
        except GeneratorExit:  # the browser went away mid-reply: still save, just don't talk to it
            closed = True
            raise
        except Exception as e:  # surface errors in the UI instead of hanging
            traceback.print_exc()
            yield {"type": "error", "message": f"{type(e).__name__}: {e}"}
        finally:
            self.session.save(self.cfg.sessions_dir)
            self._maybe_extract()
            if not closed:
                yield self._state_event()
                yield {"type": "done"}

    def _maybe_extract(self) -> None:
        """Ongoing knowledge: once enough new teaching has piled up, extract it into the brain in the background."""
        text, _ = uncovered_session_text(self.session)
        if len(text) < self.cfg.brain_auto_chars or not hasattr(self.brain_llm, "structured"):
            return

        def work():
            try:
                meta = self.materials.meta(self.session.course) if self.session.course else {}
                extract_session(self.brain_llm, self.brain, self.session, min_chars=self.cfg.brain_auto_chars, subject_hint=meta.get("name", ""))
                self.session.save(self.cfg.sessions_dir)
            except Exception:
                traceback.print_exc()

        threading.Thread(target=work, daemon=True).start()

    def _last_user_text(self) -> str:
        for m in reversed(self.session.messages):
            if m["role"] == "user" and isinstance(m["content"], list):
                t = " ".join(b.get("text", "") for b in m["content"] if b.get("type") == "text")
                if t.strip():
                    return t[:2000]
        return ""

    def _send(self, text: str, attachments: list[dict], answer: dict | None = None) -> Iterator[Event]:
        s = self.session
        text = text.strip()
        if answer:
            from .tools.interaction_tools import answer_message

            q = s.questions.get(answer.get("qid", ""))
            if not q:
                yield {"type": "error", "message": "That question no longer exists."}
                return
            if q.get("answer") is not None:
                yield {"type": "error", "message": "You already answered that one."}
                return
            from .tools.interaction_tools import run_code

            blocks, verdict = answer_message(q, answer, runner=lambda code, tests: run_code(code, tests, self.cfg, s.id))
            q["answer"] = {k: v for k, v in answer.items() if k != "qid"}
            q["verdict"] = verdict
            s.messages.append({"role": "user", "content": [*attachments, *blocks]})
            yield {"type": "answered", "qid": q["id"], "verdict": verdict, "feedback": q.get("feedback")}
            yield {"type": "state", "state": self._state_event()["state"]}
            yield from self._respond()
            return
        if text.startswith("/"):
            text, events = self._command(text)
            yield from events
            if text is None:
                return
        if not text and not attachments:
            return

        content: list[dict] = [*attachments]
        if text:
            content.append({"type": "text", "text": text})
        s.messages.append({"role": "user", "content": content})
        if s.title == "New session" and text:
            s.title = text[:60] + ("…" if len(text) > 60 else "")
        yield from self._respond()

    def _respond(self) -> Iterator[Event]:
        s = self.session
        content = s.messages[-1]["content"]
        if hasattr(self.llm, "run_turn"):
            # Subscription backend: Claude Code runs the tool loop; we just relay its events.
            yield from self.llm.run_turn(self, content)
            return

        tool_specs = [t.spec() for t in self.tools.values()]
        for step in range(self.cfg.max_steps):
            result: TurnResult | None = None
            for kind, payload in self.llm.stream(self.system_prompt(), self._trimmed_messages(), tool_specs, self.cfg.max_tokens):
                if kind == "text":
                    yield {"type": "text", "text": payload}
                elif kind == "final":
                    result = payload
            assert result is not None
            s.add_usage(result.usage)
            s.messages.append({"role": "assistant", "content": result.content or [{"type": "text", "text": "…"}]})

            uses = [b for b in result.content if b.get("type") == "tool_use"]
            if result.stop_reason == "max_tokens" and not uses:
                yield {"type": "text", "text": "\n\n*(cut off: say “continue”)*"}
            if not uses:
                return

            results = []
            for u in uses:
                tool = self.tools.get(u["name"])
                yield {
                    "type": "tool_start",
                    "id": u["id"],
                    "name": u["name"],
                    "label": tool.label if tool else u["name"],
                    "secret": bool(tool and tool.secret),
                    "input": None if (tool and tool.secret) else _preview(u["input"]),
                }
                r = self._run_tool(tool, u)
                s.tool_meta[u["id"]] = {"summary": r.summary, "images": r.images, "card": r.card, "question": r.question, "demo": r.demo}
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": u["id"],
                        "content": r.content,
                        **({"is_error": True} if r.is_error else {}),
                    }
                )
                yield {
                    "type": "tool_end",
                    "id": u["id"],
                    "ok": not r.is_error,
                    "summary": r.summary,
                    "images": r.images,
                    "card": r.card,
                    "question": r.question,
                    "demo": r.demo,
                    "secret": bool(tool and tool.secret),
                }
                if r.state_changed:
                    yield self._state_event()
            s.messages.append({"role": "user", "content": results})
            s.save(self.cfg.sessions_dir)

        yield {"type": "text", "text": "\n\n*(I hit my step limit for one message. Say “continue” to keep going.)*"}

    def _run_tool(self, tool: Tool | None, use: dict) -> ToolResult:
        if tool is None:
            return ToolResult(f"Unknown tool {use['name']}", is_error=True, summary="unknown tool")
        blocked = self._phase_block(tool.name, use.get("input") or {})
        if blocked:
            return ToolResult(blocked, is_error=True, summary="not yet")
        ctx = ToolContext(self.cfg, self.session, self.learner, self.materials, self.skills(), llm=self.brain_llm, brain=self.brain)
        try:
            return tool.fn(use.get("input") or {}, ctx)
        except KeyError as e:
            return ToolResult(f"Missing required argument {e}", is_error=True, summary="bad arguments")
        except Exception as e:
            traceback.print_exc()
            return ToolResult(f"Tool failed: {type(e).__name__}: {e}", is_error=True, summary="failed")

    # Each phase has its own job; tools that belong to another phase are refused with a reason (all agents).
    PROBE_BLOCKED = {"plan_init", "plan_focus", "plan_confirm", "plan_mark", "brain_add", "commit_answer", "ask_code", "show_demo", "add_flashcards"}

    def _phase_block(self, name: str, args: dict) -> str | None:
        s = self.session
        if s.phase == "probe":
            if name in self.PROBE_BLOCKED:
                return ("You're in the probe: measuring, not teaching. Finish with probe_done (goal, strands, floor, ceiling, "
                        "start_from) before planning or teaching.")
            if name == "ask_question" and args.get("role") not in (None, "probe"):
                return "During the probe, questions have role 'probe'."
        if s.plan and not s.plan.get("confirmed") and not s.plan.get("completed"):
            if name in ("plan_focus", "ask_code", "show_demo") or (name in ("ask_question", "ask_parsons", "ask_fill", "ask_predict", "ask_solve") and args.get("node")):
                return "The learner hasn't approved the plan yet. Present the approach, ask them to confirm, and wait (plan_confirm when they agree)."
        return None

    def _state_event(self) -> Event:
        st = self.session.ui_state(self.llm.model)
        st["learner"] = self.learner.overview()
        st["session_knowledge"] = [
            {"id": n["id"], "statement": n["statement"], "kind": n["kind"]} for n in self.brain.session_nodes(self.session.id)
        ][-40:]
        st["brain"] = self.brain.stats()
        st["side"] = self.session.side[-20:]
        from .flashcards import Flashcards

        st["flashcards"] = Flashcards.shared(self.cfg.data_dir / "flashcards.json").stats()
        if self.session.plan:
            mm = self.learner.mastery_map(self.session.course)
            from .store import slugify as _sl

            st["plan_progress"] = plan_progress(self.session.plan)
            st["plan_mastery"] = {n["id"]: mm.get(_sl(n["concept"])) for n in self.session.plan["nodes"] if n.get("concept")}
        elif self.session.course:
            ap = self.learner.course(self.session.course).get("active_plan")
            st["resumable_plan"] = {"goal": ap["goal"], **{k: v for k, v in plan_progress(ap).items() if k != "statuses"}} if ap and not ap.get("completed") else None
        if self.memory.fired:
            st["recall"] = self.memory.fired
        st["billing"] = getattr(self.llm, "billing", "api")
        if st["billing"] != "api":
            st["cost_usd"] = 0  # covered by your plan (or local): nothing to meter
        st["agent"] = getattr(self.llm, "agent_label", None) or type(self.llm).__name__
        st["courses"] = self.materials.courses()
        a = (load_profile(self.cfg.profile_path).get("adhd") or {})
        st["break_every"] = a.get("break_every_minutes") if a.get("enabled") else None
        return {"type": "state", "state": st}

    def side_answer(self, question: str) -> str:
        """Answer a side question without touching the lesson: own context, no tools, kept in session.side."""
        from .turns import render_history

        hist = render_history(self.session, max_chars=6000) if self.session.messages else ""
        mem = self.memory.context_for(question, self.session.course)
        prompt = (
            "You are the learner's tutor answering a quick SIDE QUESTION asked in a side panel during a lesson. Answer it "
            "directly and briefly (under ~150 words, LaTeX for math), connect it to the lesson if useful, and don't continue "
            "or change the lesson itself. If it needs a long answer, give the gist and suggest exploring it after the lesson.\n\n"
            + (f"<lesson_so_far>\n{hist}\n</lesson_so_far>\n\n" if hist else "")
            + (f"<their_memory>\n{mem}\n</their_memory>\n\n" if mem else "")
            + f"Side question: {question}"
        )
        ans = self.llm.complete(prompt, max_tokens=700)
        self.session.side.append({"q": question, "a": ans, "t": datetime.now().strftime("%H:%M")})
        self.session.save(self.cfg.sessions_dir)
        return ans

    def _public_question(self, q: dict | None) -> dict | None:
        if not q:
            return None
        full = self.session.questions.get(q["id"], {})
        out = dict(q)
        if full.get("answer") is not None:
            out["answer"] = full["answer"]
            out["verdict"] = full.get("verdict")
            if full.get("feedback") is not None:
                out["feedback"] = full["feedback"]
        return out

    # ----------------------------------------------------------------- history
    def transcript(self) -> list[dict]:
        """Messages reshaped for the UI (text + tool chips + images), hiding raw tool payloads."""
        out: list[dict] = []
        results: dict[str, dict] = {}
        for m in self.session.messages:
            if m["role"] == "user" and isinstance(m["content"], list):
                for b in m["content"]:
                    if b.get("type") == "tool_result":
                        results[b["tool_use_id"]] = b
        for m in self.session.messages:
            if m["role"] == "user":
                blocks = m["content"] if isinstance(m["content"], list) else [{"type": "text", "text": m["content"]}]
                if all(b.get("type") == "tool_result" for b in blocks):
                    continue
                text = "\n".join(b["text"] for b in blocks if b.get("type") == "text" and not b["text"].startswith("[tutor-only]"))
                n_att = sum(b.get("type") in ("image", "document") for b in blocks)
                out.append({"role": "user", "text": text, "attachments": n_att})
            else:
                item = {"role": "assistant", "parts": []}
                for b in m["content"]:
                    if b["type"] == "text":
                        item["parts"].append({"kind": "text", "text": b["text"]})
                    elif b["type"] == "tool_use":
                        tool = self.tools.get(b["name"])
                        r = results.get(b["id"], {})
                        meta = self.session.tool_meta.get(b["id"], {})
                        item["parts"].append(
                            {
                                "kind": "tool",
                                "label": tool.label if tool else b["name"],
                                "name": b["name"],
                                "ok": not r.get("is_error"),
                                "secret": bool(tool and tool.secret),
                                "input": None if (tool and tool.secret) else _preview(b["input"]),
                                "summary": meta.get("summary", ""),
                                "card": meta.get("card", ""),
                                "demo": meta.get("demo"),
                                "question": self._public_question(meta.get("question")),
                                "images": meta.get("images", []),
                            }
                        )
                # merge consecutive assistant messages (tool loops) into one bubble
                if out and out[-1]["role"] == "assistant":
                    out[-1]["parts"] += item["parts"]
                else:
                    out.append(item)
        return out


def _preview(inp: dict) -> str:
    if "code" in inp:
        return inp["code"]
    s = json.dumps(inp, ensure_ascii=False, indent=1)
    return s if len(s) < 1500 else s[:1500] + "…"
