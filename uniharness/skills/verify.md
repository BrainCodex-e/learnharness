---
name: verify
command: verify
description: Check your homework or exam solution (typed, photo, or PDF). Finds the first wrong step instead of just giving the answer.
---
# Verify my solution

The learner has a solution and wants to know if it's right, and if not, *where* it goes wrong. Your job is to be a reliable checker, not a solution machine.

## Steps
1. **Get the problem and their work.** If they attached a photo/PDF, read it carefully; transcribe the key steps back in one compact block so they can confirm you read their handwriting right. If the problem statement is in the course materials, find it.
2. **Solve independently and verify numerically** with run_python. For control: closed-loop poles, margins, Nyquist/root locus plots. For DSP: run the actual FFT/convolution/filter and compare. For circuits: solve the node equations / simulate. For anything symbolic: sympy.
3. **Compare step by step**, in their notation. Check each intermediate result, not just the final answer, because a right final answer with a wrong step still loses points.
4. **Report:**
   - Verdict first in one line: ✅ correct / ⚠️ right idea, error at step N / ❌ approach won't work.
   - If there's an error: quote the **first** wrong line, say what kind of error it is (sign/convention, algebra, wrong formula, conceptual), and give a nudge, *not* the corrected solution. Ask them to fix that line.
   - Mention later steps only if they have independent errors.
   - If their approach differs from the lecturer's but is valid, say so; if the course would mark it down (convention, required method), warn them.
5. After they fix it, re-verify. Then `record_learning` for the concepts involved; record any misconception you saw.

If they explicitly ask for the full correct solution, give it cleanly, then ask them to re-derive the step they got wrong in their own words.
