"""Tools for the brain (knowledge graph) and for the probe (measuring what the learner knows)."""

from __future__ import annotations

from ..brain import EXTRACT_SCHEMA, import_files, unimported_files
from . import Tool, ToolContext, ToolResult, obj

LEVELS = {"solid": "✅", "partial": "🟡", "gap": "⭕", "untested": "·"}


# --------------------------------------------------------------------- brain
def t_search(args, ctx: ToolContext) -> ToolResult:
    scope = args.get("scope", "all")
    course = ctx.session.course
    hits = ctx.brain.search(args["query"], course, int(args.get("k", 10)), only_course=(scope == "course"))
    if not hits:
        return ToolResult("Nothing in the brain matches yet.", summary="no matches")
    nodes, chains = ctx.brain.expand([h for h, _ in hits], limit=30)
    return ToolResult(ctx.brain.describe(nodes, chains, ctx.learner.mastery_map()), summary=f"brain: {len(hits)} related")


def t_add(args, ctx: ToolContext) -> ToolResult:
    payload = {"propositions": args.get("propositions") or [], "chains": args.get("chains") or []}
    r = ctx.brain.merge(payload, ctx.session.course, {"type": "session", "ref": ctx.session.id})
    msg = f"{len(r['created'])} new, {len(r['reused'])} already known, {len(r['chains'])} chain(s)."
    ids = ", ".join(r["created"] + r["reused"])
    return ToolResult(f"{msg} Node ids: {ids}", summary=f"+{len(r['created'])} to brain", state_changed=True)


def t_node(args, ctx: ToolContext) -> ToolResult:
    d = ctx.brain.node_detail(args["id"])
    if not d:
        return ToolResult("No such node.", is_error=True)
    lines = [f"[{d['id']}] {d['statement']}", f"kind: {d['kind']} · concepts: {', '.join(d['concepts'])} · courses: {', '.join(d['courses'])}"]
    for b in d["because"]:
        lines.append("because: " + " + ".join(f"[{p['id']}] {p['statement']}" for p in b["premises"]) + (f" ({b['why']})" if b["why"] else ""))
    for l in d["leads_to"]:
        lines.append(f"leads to: [{l['id']}] {l['statement']}")
    lines.append("sources: " + "; ".join(f"{s.get('type')}:{s.get('ref', '')}" for s in d["sources"]))
    return ToolResult("\n".join(lines), summary=d["id"])


def t_import(args, ctx: ToolContext) -> ToolResult:
    course = ctx.materials.resolve(args.get("course", "")) if args.get("course") else ctx.session.course
    if not course:
        return ToolResult("No active course.", is_error=True)
    pending = unimported_files(ctx.brain, ctx.materials, course)
    files = args.get("files") or pending
    if not files:
        return ToolResult("All course files are already in the brain.", summary="up to date")
    files = files[:3]  # keep one tool call short; the UI's import button handles bulk imports
    r = import_files(ctx.llm, ctx.brain, ctx.materials, course, files)
    left = len([f for f in pending if f not in files])
    return ToolResult(
        f"Imported {', '.join(files)}: {r['created']} new propositions, {r['chains']} chains."
        + (f" {left} more file(s) not yet imported." if left else ""),
        summary=f"+{r['created']} from files",
        state_changed=True,
    )


# --------------------------------------------------------------------- probe
def t_begin_probe(args, ctx: ToolContext) -> ToolResult:
    ctx.session.phase = "probe"
    ctx.session.assessment = None
    return ToolResult(
        "Probe phase on. Measure first; don't teach yet. Finish with probe_done.", summary="measuring", state_changed=True
    )


def t_probe_done(args, ctx: ToolContext) -> ToolResult:
    s = ctx.session
    strands = args.get("strands") or []
    course = s.course
    for st in strands:
        lvl = st.get("level")
        if not course or lvl == "untested" or not st.get("concept"):
            continue
        outcome = {"solid": "correct", "partial": "partial", "gap": "wrong"}.get(lvl)
        if outcome:
            ctx.learner.record(course, st["concept"], outcome, "probe: " + st.get("evidence", ""))
    s.assessment = {k: args.get(k) for k in ("goal", "strands", "floor", "ceiling", "start_from")}
    s.phase = "teach"
    lines = [f"**Where you are** · goal: {args.get('goal', '')}"]
    for st in strands:
        lines.append(f"- {LEVELS.get(st.get('level'), '·')} **{st.get('concept', '')}**: {st.get('evidence', '')}")
    lines.append("")
    if args.get("floor"):
        lines.append(f"**Solid ground:** {args['floor']}  ")
    if args.get("ceiling"):
        lines.append(f"**Edge:** {args['ceiling']}  ")
    if args.get("start_from"):
        lines.append(f"**Starting from:** {args['start_from']}")
    card = "\n".join(lines)
    return ToolResult(
        "Assessment saved and shown to the learner as a card. Now plan: draw the map with plan_init from start_from to the goal (mark strands they hold as held), explain the approach, and ask them to confirm.",
        summary="assessment",
        card=card,
        state_changed=True,
    )


PROP_ITEM = EXTRACT_SCHEMA["properties"]["propositions"]["items"]
CHAIN_ITEM = EXTRACT_SCHEMA["properties"]["chains"]["items"]

TOOLS = [
    Tool(
        "brain_search",
        "Search the learner's knowledge brain (graph of propositions learned across ALL courses and imported materials). "
        "Returns matching propositions plus the reasoning chains around them (why they hold, what they lead to) and the "
        "learner's mastery. Use to find what they already know, and to connect a new idea to something from another course.",
        obj(
            {
                "query": {"type": "string"},
                "scope": {"type": "string", "enum": ["all", "course"], "default": "all"},
                "k": {"type": "integer", "default": 10},
            },
            ["query"],
        ),
        t_search,
        label="Searching your brain",
    ),
    Tool(
        "brain_add",
        "Store knowledge in the brain once a teaching step has landed: atomic, self-contained, objective propositions "
        "(define symbols inside the statement; no 'this'/'it'; nothing about the learner) and reasoning chains "
        "(premises jointly ⇒ conclusion, with a one-line why). Premises/conclusions may be your keys (p1…) or existing "
        "node ids (n42…). Link new ideas to existing nodes whenever there is a real reasoning step: that's what makes the "
        "brain a graph and not a list. Duplicates are merged automatically.",
        obj(
            {
                "propositions": {"type": "array", "items": PROP_ITEM},
                "chains": {"type": "array", "items": CHAIN_ITEM},
            },
            ["propositions"],
        ),
        t_add,
        label="Adding to your brain",
    ),
    Tool(
        "brain_node",
        "Look at one brain node in full: why it holds, what it leads to, where it came from.",
        obj({"id": {"type": "string"}}, ["id"]),
        t_node,
        label="Looking in your brain",
    ),
    Tool(
        "brain_import",
        "Read course files (lecture notes, PDFs) into the brain so their knowledge is searchable as a graph. Imports up to "
        "3 not-yet-imported files per call (or the files you list). Mention that the 🧠 button can import everything.",
        obj({"files": {"type": "array", "items": {"type": "string"}}, "course": {"type": "string"}}),
        t_import,
        label="Reading files into your brain",
    ),
    Tool(
        "begin_probe",
        "Start the probe phase for a new learning goal: measure what the learner already knows before teaching anything.",
        obj({"goal": {"type": "string"}}),
        t_begin_probe,
        label="Measuring what you know",
    ),
    Tool(
        "probe_done",
        "End the probe with an assessment. For each strand the goal depends on: level solid/partial/gap/untested with "
        "the evidence (what their answer showed about their reasoning). floor = what they can reliably reason from; "
        "ceiling = where their reasoning ran out; start_from = where teaching should begin. Shown to the learner as a card.",
        obj(
            {
                "goal": {"type": "string"},
                "strands": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "concept": {"type": "string"},
                            "level": {"type": "string", "enum": list(LEVELS)},
                            "evidence": {"type": "string"},
                        },
                        "required": ["concept", "level"],
                    },
                },
                "floor": {"type": "string"},
                "ceiling": {"type": "string"},
                "start_from": {"type": "string"},
            },
            ["goal", "strands", "start_from"],
        ),
        t_probe_done,
        label="Assessment",
    ),
]

