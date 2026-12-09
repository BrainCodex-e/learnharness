# UniHarness

A personal teaching agent for **any** university course: engineering, sciences, medicine, law, humanities, languages. It first **measures what you already know**, then teaches from exactly there, and stores everything you learn in a **brain**: a knowledge graph shared across all your courses.

- **Probe first:** before teaching a new goal, it asks a few sharp questions to find your floor (what you reliably reason from) and your ceiling (where your reasoning runs out). You get an assessment card, then a plan from that point to the goal.
- **The brain:** every idea that lands becomes a proposition in a graph, linked by reasoning chains ("these premises ⇒ this conclusion"). The same idea learned in two courses is one node with both tags, so it can bridge from DSP to probability to neuroscience. It's searched on every message (graph-RAG) and you can browse it (🧠 button).
- **Modes (skills):** `/teach`, `/practice`, `/grill`, `/verify`, `/quick`, `/stuck`, `/lecture`, `/exam`, `/feynman`, `/intuition`, `/cheatsheet`, plus any you write yourself.
- **Checks itself:** computable claims go through real Python (numpy, scipy, sympy, python-control) before you see them; factual claims are grounded in your course materials with file+page.
- **Knows you:** a learner model per course (what's solid, learning or shaky, your misconceptions, spaced-repetition reviews, exam dates).
- **Knows the course:** searches your lecture PDFs/notes/homework, and a `conventions.md` per course keeps it in your lecturer's notation.
- **Built for ADHD:** short chunks, one question at a time, a visible plan, a parking lot for tangents, a focus timer with break nudges, a 10-minute `/quick` mode for low-energy days, and a focus mode that hides everything else.

The teaching approach is inspired by [LearnHarness](https://github.com/amosblomqvist/learnharness): find where your understanding ends, plan the shortest path to the goal, then teach one reasoning step at a time with a check after each step. The code here is a separate, much smaller Python implementation.

---

## Quick start

```bash
cd uniharness
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e .
export ANTHROPIC_API_KEY=sk-ant-...                     # Windows: setx ANTHROPIC_API_KEY sk-ant-...
uniharness                                              # opens http://localhost:8765
```

Then:

1. Pick **+ New course…** in the sidebar (e.g. "Control Systems").
2. Click **+ files** and add lecture PDFs, homework, past exams, and photos of the board.
3. Open `data/courses/<course>/conventions.md` and write down your lecturer's quirks (contour direction, sign conventions, DFT definition…). The agent also adds to this file when you correct it.
4. Click a mode, or just type. `/` opens the command menu.

Prefer the terminal? `uniharness cli` (math shows as raw LaTeX there).

## Modes

| Command | What it's for |
|---|---|
| `/teach <topic>` | Learn something properly: probe → plan → one step + one check at a time |
| `/practice <topic>` | Exam-style problems in your course's style; the answer is verified and locked in *before* you see the problem; hint ladder |
| `/grill <topic>` | Rapid-fire escalating questions with a score. Finds the holes before the exam does |
| `/verify` | Attach your homework (photo/PDF/text): it finds the **first wrong step** instead of handing you the answer |
| `/stuck` | Socratic hints to get unstuck on a problem without it being done for you |
| `/quick` | 10 minutes, zero decisions: due reviews + quick wins. For days when starting is the hard part |
| `/lecture <file>` | Walk through a specific lecture in your lecturer's notation, then save a summary note |
| `/exam` | Plan backwards from an exam date in short, realistic sessions, saved as a note |
| `/feynman <topic>` | You explain; it plays a curious confused student and pokes holes |
| `/intuition <topic>` | Plots and physical pictures for things you can compute but don't *feel* |
| `/cheatsheet <topic>` | A verified formula sheet in your course's notation |

Other commands: `/course <name>`, `/park <thought>`, `/break`, `/normal`, `/done` (saves a summary so next session picks up where you stopped), `/help`.

You don't have to use commands; asking "quiz me on root locus" switches modes by itself.

## The probe: starting where you are

`/teach`, `/lecture` (and plain "explain X" for anything non-trivial) start in a **probe phase** (🔍 badge in the top bar):

1. The goal is made concrete ("understand entropy" → "predict the sign of ΔS for common processes and say why").
2. The brain and learner model are checked first: what you've shown before isn't re-tested, and knowledge from *other* courses counts.
3. A few questions, one at a time, chosen so different mental models give different answers. It asks for your reasoning, not definitions.
4. Binary search for your edge: a strong answer jumps ahead, a miss narrows back.
5. You get a card: ✅ solid / 🟡 partial / ⭕ gap per strand, your floor, your edge, and where teaching starts. Those results go into your learner model.

The rules live in `uniharness/prompts/probe.md`; edit them to change how it measures.

## The brain

```
global brain ── every proposition from every course (one node per idea, tagged with all its courses)
  ├─ course     nodes tagged with that course: its local knowledge
  └─ session    nodes created/reinforced in one lesson: "Learned this session" in the sidebar
```

**What's stored:** propositions (atomic, self-contained, objective statements: definitions, facts, results, methods, intuitions, examples, pitfalls) and reasoning chains (premises ⇒ conclusion, with a one-line why). It stores *knowledge*, not grades. How well **you** hold each idea is in the learner model, linked by concept name, and that's what colours the graph (solid / learning / shaky / untested).

**How it fills up:**
- *Live:* when a teaching step lands, the tutor calls `brain_add`, linking the new idea to what it came from.
- *Ongoing:* once enough new teaching piles up in a session (and at `/done`), a background extractor reads what was taught and adds what the live writes missed. Duplicates merge automatically.
- *Imports:* 🧠 → pick a course → **Import course files** reads lecture PDFs/notes into the graph.

**How it's used:** every message, the most relevant propositions *plus their reasoning chains* are retrieved into the tutor's context (lexical BM25 + fuzzy trigram search, then one hop along the graph). The probe uses it to skip what you know, the teacher uses it to bridge from what you know, `/practice` and `/grill` use it to pick topics and mix courses.

**Browsing it:** 🧠 (Ctrl+B) opens the graph. Filter by course, this session, or search. Click a node to see why it holds, what it leads to, where you met it (jump back to that lesson), and buttons for *Teach me this*, *Grill me*, *Why is this true?*

Stored as plain JSON in `data/brain/graph.json`. The extractor model is `UNIHARNESS_BRAIN_MODEL` (default `claude-sonnet-5-5`).

## Your own modes

A mode is a Markdown file. Put it in `data/skills/` and it appears in the sidebar and the `/` menu:

```markdown
---
name: derive-it
command: derive
description: Derive a formula with me doing each step.
---
Instructions for the agent, in plain language…
```

Add `probe: true` to the header to make the mode start with the probe phase. A file with the same `name` as a built-in mode **replaces** it, so you can make `/grill` harsher or `/teach` slower without touching code. See `examples/skills/derive-it.md`. The built-in modes in `uniharness/skills/` are good templates.

## How you like to learn

Click **⚙ How I like to learn** (or edit `data/profile.yaml`). Everything there goes into the agent's instructions on every message:

```yaml
language: English            # math always stays in LaTeX
adhd:
  enabled: true
  chunk_words: 120           # max new material before you're asked something
  one_question_at_a_time: true
  break_every_minutes: 25
  park_tangents: true
  ...
about_me: |
  Free text: how you learn, what annoys you, what works.
```

## Your data

Everything is plain files in `data/` that you can open, edit, back up or sync:

```
data/
  profile.yaml                  how you like to be taught
  learner.json                  how well YOU hold each concept (mastery, misconceptions, reviews, exams)
  brain/graph.json              the knowledge graph: propositions + reasoning chains, all courses
  courses/<course>/
    conventions.md              your lecturer's notation, always in context
    materials/                  PDFs, slides, homework, photos
    notes/                      summaries, cheat sheets, exam plans the agent saved
  skills/                       your own modes
  sessions/                     every conversation, plus generated plots
```

Change the location with `UNIHARNESS_DATA=/path/to/folder`. Point it at a synced folder (Drive, Dropbox) to use the same data on two computers.

## How it works

```
your message
  → system prompt = teaching doctrine + probe rules + your profile + active course
                    (conventions, files, learner model, last session) + phase (probe/teach)
                    + brain context retrieved for this message + active mode
  → Claude streams a reply and may call tools
  → tools run (Python check, search materials, update learner model, plan…)
  → results go back to Claude → repeat until it answers (max 24 steps)
```

| File | Role |
|---|---|
| `agent.py` | The loop, the system prompt, slash commands, context trimming |
| `llm.py` | Anthropic streaming client with prompt caching, plus a scripted fake for tests |
| `tools/python_exec.py` | Sandboxed-ish Python runner; plots go to both you and the model |
| `tools/materials.py` | Courses, PDF text extraction, BM25 search (no vector DB needed) |
| `brain.py` | Knowledge graph: storage, dedupe/merge, graph-RAG retrieval, LLM extraction, imports |
| `tools/brain_tools.py` | `brain_search`, `brain_add`, `brain_node`, `brain_import`, `begin_probe`, `probe_done` |
| `search.py` | BM25 + trigram similarity used by materials and the brain |
| `prompts/probe.md` | The probe rules |
| `tools/learner.py` | Learner model + spaced repetition |
| `tools/session_tools.py` | Plan, parking lot, locked practice answers, mode switching, wrap-up |
| `prompts/base.md` | The teaching approach: edit it to change how it teaches everywhere |
| `skills/*.md` | The modes |
| `server.py`, `web/index.html` | Local web app (FastAPI + server-sent events, KaTeX math, d3 graph view, all bundled offline) |

To add a tool: write a function `(args, ctx) -> ToolResult`, wrap it in a `Tool(...)` with a JSON schema, and add it to a `TOOLS` list.

## Model & cost

Defaults to `claude-opus-5-5` for teaching quality. For a cheaper, faster option: `export UNIHARNESS_MODEL=claude-sonnet-5-5`. The top bar shows a rough running cost per session. The prices are estimates in `llm.py`; check them against current pricing. Prompt caching keeps long sessions cheaper.

Other settings (environment variables): `UNIHARNESS_MAX_STEPS`, `UNIHARNESS_PY_TIMEOUT`, `UNIHARNESS_MAX_TOKENS`, `UNIHARNESS_KEEP_TOOL_RESULTS`.

## Notes

- `run_python` executes model-written code **on your computer** (separate process, timeout, working folder inside `data/sessions/`). It's not a security sandbox; it's meant for math. Don't point the app at materials you don't trust.
- The server listens on `127.0.0.1` only. Don't expose it to a network.
- Tests: `pip install -e .[dev] && pytest`. They use a scripted fake model, so no API key is needed.
