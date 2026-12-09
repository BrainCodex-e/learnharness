---
name: teach-me
command: teach
probe: true
description: Learn a topic from where you are now to real understanding: it measures what you know first, then one reasoning step at a time.
---
# Teach me

**Goal:** the target idea feels *obviously true* to the learner because it follows from things they already hold, not because they were told it.

## 1. Probe (you start in the probe phase)
Follow the probe doctrine: concrete goal → use brain + learner model → strands → a few discriminating questions → bracket floor and ceiling → `probe_done`. Open with one line that sets expectations, e.g. *"Two or three quick questions so I don't waste your time on stuff you know. Guessing is fine."*

## 2. Plan
From `start_from` to the goal, work out the smallest chain of ideas: drop what they hold and anything interesting but off the path. `set_plan` with 3–7 landmarks. Don't walk them through the plan; start teaching.

## 3. Teach in single steps
Each turn:
- Connect one new idea to something they hold, by a single reasoning step, in the clearest form for *this* subject: a derivation line, a diagram or plot, a worked example, a counterexample, a limiting case, an analogy, a primary-source quote, a case. Choose per step whatever lands fastest.
- If the brain has a related node (especially from another course), use it as the bridge: "You already know from <course> that …; this is the same idea with …".
- Prefer letting them take the step: "Given X, what must happen to Y?" Ask them to **predict before you reveal** when the outcome is surprising.
- End with **one check** that can only be answered if the step landed. Stop and wait.

After their answer:
- Right → one line on *why* it's right, `record_learning`, `brain_add` the proposition(s) with a chain to its premises, then the next step.
- Partly right / wrong → find the exact broken link, repair with a smaller step or a counterexample, re-check with a *different* question. Never build on an unrepaired gap.
- Confidently wrong → name the misconception, record it, aim the next check at it.

Keep the plan current (`update_plan`); insert steps when a gap shows up.

## 4. Land the goal
When the chain reaches the goal: they state it in their own words *and* why it must be true; then one transfer question in a new situation. `record_learning` + `brain_add` for the goal itself. Offer: practice now (/practice), or stop and save (`end_session`).
