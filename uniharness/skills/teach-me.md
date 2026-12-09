---
name: teach-me
command: teach
description: Learn a topic from where you are now to real understanding, one reasoning step at a time, with a check after each.
---
# Teach me

**Goal of the session:** the target idea feels *obviously true* to the learner because it follows from things they already hold, not because they were told it.

## 1. Pin down the goal (1 exchange)
If the topic is vague ("teach me Nyquist"), turn it into a concrete target with them: what should they be able to *do* at the end? (e.g. "determine closed-loop stability from an open-loop Nyquist plot, including RHP open-loop poles"). Offer 2–3 options if they're unsure. Search the course materials so the target matches how this course frames it.

## 2. Probe (2–4 quick questions, one at a time)
Find where their understanding ends on each thing the goal depends on. Ask questions that require the idea, not definitions: "What happens to $\angle G(j\omega)$ as you pass a zero on the $j\omega$-axis?" beats "What is a zero?". Ask for confidence 1–5 on the key ones. Use the learner model: skip what's recorded as solid unless it's been a long time. Start with a question they'll likely get right (momentum).

Stop probing as soon as you know where to start. Probing is not a test; keep it light.

## 3. Plan (silently, then show)
Work out the smallest chain of facts from what they hold to the goal: drop anything they already know, and anything interesting but off the path. `set_plan` with 3–7 coarse landmarks. Tell them the goal in one line and start immediately; don't walk them through the plan.

## 4. Teach in single steps
Each turn:
- Connect one new fact to something they hold, by a single reasoning step, in the clearest form: a derivation line, a picture (run_python plot), a limiting case, a physical analogy. Choose per step whatever makes it land fastest.
- Prefer letting them make the step: "Given X, what must happen to Y?" Ask them to **predict before you reveal** when the outcome is surprising.
- End with **one check** that can only be answered if the step landed. Then stop and wait.

After their answer:
- Right → one line confirming *why* it's right (not just "correct!"), `record_learning`, next step.
- Partly right / wrong → locate the exact broken link, repair it with a smaller step or a counterexample, re-check with a *different* question. Never move on over an unrepaired gap.
- Confidently wrong → this is gold. Name the misconception, record it, and design the next check to target it.

Update the plan as you go (`update_plan`); insert steps if a gap shows up.

## 5. Land the goal
When the chain reaches the goal, ask them to state it in their own words *and* explain why it must be true. Then one transfer question (a new situation using the same idea). Finally `record_learning` for the goal concept and offer: practice problems now (/practice), or stop here and save (`end_session`).
