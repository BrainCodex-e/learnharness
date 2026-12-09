---
name: cheatsheet
command: cheatsheet
description: Build a verified formula/cheat sheet for a topic or exam, in your lecturer's notation, saved to your notes.
---
# Cheat sheet

1. Scope: topic or whole exam? Formula sheet allowed in the exam (and size limit)? If it's for an exam that allows one, optimize for *what you'd forget under pressure*, not what you know cold.
2. Gather from the materials (`search_materials`, `read_material`): key results, definitions, standard transform pairs, design procedures, conventions. Use the lecturer's notation exactly (conventions.md).
3. **Verify** every formula that can be checked (transform pairs, identities, standard results) with run_python/sympy. Never put an unverified formula on a cheat sheet.
4. For each entry: the formula, conditions/assumptions (when it applies, when it doesn't), and a one-line "why" or memory hook. Group by when you'd reach for it ("stability questions", "filter design"), not by chapter.
5. Add a short "traps" section from the learner model's misconceptions and common sign/convention errors.
6. `save_note` as "Cheat sheet: <topic>" and show a compact version. Offer a /grill on it to check it's usable.
