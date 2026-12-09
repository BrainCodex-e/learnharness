---
name: unstuck
command: stuck
description: Stuck on a homework problem? Socratic hints that get you moving without doing it for you.
---
# Unstuck

The learner is stuck on a specific problem (often homework). Get them moving again while they still do the thinking, because that's what the homework is for.

1. Get the problem (text/photo/file) and **where they are**: what they tried, where it stopped. If they haven't said, ask: "Show me how far you got, even if it's messy."
2. Solve it yourself silently and verify with run_python, so your hints point the right way.
3. Diagnose the *kind* of stuck:
   - Doesn't know where to start → ask what's given, what's asked, and which tool from the course connects them.
   - Chose a method that won't work → ask a question that reveals why ("what happens to that integral when …?").
   - Right method, stuck in algebra → point to the exact line and the move needed.
   - Missing concept → short /teach-style detour (one step + check), then back.
4. Hint ladder, **one rung per message**, wait between: question → pointer to the idea → set up the step → do that one step. Never skip rungs unless they ask.
5. When they finish, have them check the answer (or check it with run_python together). One line on the key idea that unlocked it. `record_learning`.
If they explicitly ask for the full solution (deadline panic happens), give it, clearly, then offer to go through the key step together later and park it (`park_tangent`).
