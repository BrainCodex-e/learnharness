"""Tools that shape the current session: plan, course, skill, parking lot, practice answers, wrap-up."""

from __future__ import annotations

import time
from datetime import datetime

from . import Tool, ToolContext, ToolResult, obj

STEP_STATUS = ("todo", "doing", "done", "skipped")


def t_set_course(args, ctx: ToolContext) -> ToolResult:
    slug = ctx.materials.resolve(args["course"])
    if not slug:
        names = ", ".join(c["slug"] for c in ctx.materials.courses()) or "none yet"
        return ToolResult(f"No course matches '{args['course']}'. Existing: {names}. Use create_course.", is_error=True)
    ctx.session.course = slug
    return ToolResult(f"Active course: {slug}. Its conventions and learner model are now in your context.", summary=slug, state_changed=True)


def t_set_plan(args, ctx: ToolContext) -> ToolResult:
    steps = [{"title": str(s).strip(), "status": "todo"} for s in args.get("steps", []) if str(s).strip()]
    if not steps:
        return ToolResult("A plan needs at least one step.", is_error=True)
    steps[0]["status"] = "doing"
    ctx.session.plan = {"goal": args.get("goal", ""), "steps": steps}
    return ToolResult(f"Plan set: {len(steps)} steps. It's visible to the learner in the sidebar.", summary=f"plan: {len(steps)} steps", state_changed=True)


def t_update_plan(args, ctx: ToolContext) -> ToolResult:
    plan = ctx.session.plan
    if not plan:
        return ToolResult("No plan yet; use set_plan.", is_error=True)
    steps = plan["steps"]
    if args.get("insert_after") is not None and args.get("title"):
        i = int(args["insert_after"])
        steps.insert(max(0, min(i, len(steps))), {"title": args["title"], "status": "todo"})
        return ToolResult(f"Inserted step: {args['title']}", summary="step added", state_changed=True)
    idx = int(args.get("step", 0)) - 1
    if not 0 <= idx < len(steps):
        return ToolResult(f"step must be 1..{len(steps)}", is_error=True)
    status = args.get("status", "done")
    if status not in STEP_STATUS:
        return ToolResult(f"status must be one of {STEP_STATUS}", is_error=True)
    steps[idx]["status"] = status
    if args.get("title"):
        steps[idx]["title"] = args["title"]
    # Advance the "doing" marker automatically.
    if status in ("done", "skipped") and not any(s["status"] == "doing" for s in steps):
        nxt = next((s for s in steps if s["status"] == "todo"), None)
        if nxt:
            nxt["status"] = "doing"
    done = sum(s["status"] in ("done", "skipped") for s in steps)
    return ToolResult(f"Plan: {done}/{len(steps)} done.", summary=f"plan {done}/{len(steps)}", state_changed=True)


def t_park(args, ctx: ToolContext) -> ToolResult:
    ctx.session.parked.append({"text": args["text"], "t": datetime.now().strftime("%H:%M"), "done": False})
    return ToolResult("Parked. Mention it at the next natural break.", summary="parked", state_changed=True)


def t_unpark(args, ctx: ToolContext) -> ToolResult:
    i = int(args.get("index", 1)) - 1
    if not 0 <= i < len(ctx.session.parked):
        return ToolResult("No such parked item.", is_error=True)
    item = ctx.session.parked.pop(i)
    return ToolResult(f"Picked up: {item['text']}", summary="unparked", state_changed=True)


def t_commit(args, ctx: ToolContext) -> ToolResult:
    pid = args.get("problem_id") or f"p{len(ctx.session.problems) + 1}"
    ctx.session.problems[pid] = {
        "summary": args.get("summary", ""),
        "answer": args["answer"],
        "verification": args.get("verification", ""),
        "committed_at": time.time(),
        "revealed": False,
    }
    return ToolResult(f"Answer for {pid} committed (hidden from the learner). Now pose the problem.", summary=pid, state_changed=True)


def t_reveal(args, ctx: ToolContext) -> ToolResult:
    p = ctx.session.problems.get(args["problem_id"])
    if not p:
        return ToolResult("Unknown problem id.", is_error=True)
    p["revealed"] = True
    return ToolResult(
        f"Committed answer: {p['answer']}\nVerification: {p['verification']}",
        summary=args["problem_id"],
        state_changed=True,
    )


def t_load_skill(args, ctx: ToolContext) -> ToolResult:
    from ..skills import find_by_command

    s = ctx.skills.get(args["name"]) or find_by_command(ctx.skills, args["name"])
    if not s:
        return ToolResult(f"No skill '{args['name']}'. Available: {', '.join(ctx.skills)}", is_error=True)
    ctx.session.skill = s.name
    if s.probe:
        ctx.session.phase = "probe"
    return ToolResult(
        f"Switched to {s.name}. Its instructions are now in your system prompt; follow them from your next message.\n\n{s.body}",
        summary=s.name,
        state_changed=True,
    )


def t_end(args, ctx: ToolContext) -> ToolResult:
    ctx.session.ended = True
    learned = ""
    if ctx.llm is not None and ctx.brain is not None:
        from ..brain import extract_session

        try:
            r = extract_session(ctx.llm, ctx.brain, ctx.session, min_chars=300)
            if r:
                learned = f" Brain: +{len(r['created'])} propositions, {len(r['chains'])} chains from this session."
        except Exception as e:  # extraction is a bonus; never block the wrap-up
            learned = f" (Brain extraction failed: {e})"
    if ctx.session.course:
        c = ctx.learner.course(ctx.session.course)
        c["sessions"] = (
            c["sessions"]
            + [
                {
                    "date": datetime.now().strftime("%Y-%m-%d"),
                    "session": ctx.session.id,
                    "summary": args["summary"],
                    "next_steps": args.get("next_steps", ""),
                }
            ]
        )[-20:]
        ctx.learner.save()
    if args.get("title"):
        ctx.session.title = args["title"]
    return ToolResult("Session wrapped up and saved. Next session will pick up from here." + learned, summary="saved", state_changed=True)


def t_reset_focus(args, ctx: ToolContext) -> ToolResult:
    ctx.session.focus_started_at = time.time()
    return ToolResult("Focus timer reset.", summary="timer reset", state_changed=True)


TOOLS = [
    Tool("set_course", "Switch the active course.", obj({"course": {"type": "string"}}, ["course"]), t_set_course, label="Switching course"),
    Tool(
        "set_plan",
        "Show the learner a short plan for this session in the sidebar (3–7 coarse steps from where they are to the goal). "
        "Steps are landmarks, not a script.",
        obj({"goal": {"type": "string"}, "steps": {"type": "array", "items": {"type": "string"}}}, ["goal", "steps"]),
        t_set_plan,
        label="Planning",
    ),
    Tool(
        "update_plan",
        "Mark a plan step (1-based) done/skipped/doing, rename it, or insert a new step after index `insert_after`. "
        "Adapt the plan when the learner turns out to know more or less than expected.",
        obj(
            {
                "step": {"type": "integer"},
                "status": {"type": "string", "enum": list(STEP_STATUS)},
                "title": {"type": "string"},
                "insert_after": {"type": "integer"},
            }
        ),
        t_update_plan,
        label="Updating plan",
    ),
    Tool(
        "park_tangent",
        "Park a side question or idea so it isn't lost but doesn't derail the current step.",
        obj({"text": {"type": "string"}}, ["text"]),
        t_park,
        label="Parking that for later",
    ),
    Tool("unpark", "Take a parked item (1-based index) off the parking lot when you address it.", obj({"index": {"type": "integer"}}, ["index"]), t_unpark, label="Picking up parked item"),
    Tool(
        "commit_answer",
        "BEFORE posing any practice/grill problem with a definite answer: solve it, verify with run_python, then commit "
        "the answer here. It is hidden from the learner and can't drift while you give hints. Grade against it.",
        obj(
            {
                "problem_id": {"type": "string"},
                "summary": {"type": "string", "description": "Short label shown in the sidebar, no spoilers"},
                "answer": {"type": "string"},
                "verification": {"type": "string", "description": "How it was verified (numbers from run_python)"},
            },
            ["summary", "answer"],
        ),
        t_commit,
        label="Locking in the answer",
        secret=True,
    ),
    Tool("reveal_answer", "Retrieve a committed answer when concluding a problem.", obj({"problem_id": {"type": "string"}}, ["problem_id"]), t_reveal, label="Revealing answer", secret=True),
    Tool(
        "load_skill",
        "Switch teaching mode (e.g. teach-me, grill-me, practice, verify, exam-plan). Do this when the learner's request "
        "clearly matches a mode, and tell them which mode you switched to.",
        obj({"name": {"type": "string"}}, ["name"]),
        t_load_skill,
        label="Switching mode",
    ),
    Tool(
        "end_session",
        "Wrap up: save a 2–4 sentence summary of what was covered/learned and concrete next steps, so the next session "
        "starts where this one ended. Call when the learner is done or says bye.",
        obj({"summary": {"type": "string"}, "next_steps": {"type": "string"}, "title": {"type": "string"}}, ["summary"]),
        t_end,
        label="Saving where we stopped",
    ),
    Tool("reset_focus_timer", "Reset the focus timer after the learner takes a break.", obj({}), t_reset_focus, label="Timer reset"),
]
