---
name: intuition
command: intuition
description: Build physical/geometric intuition for something you can compute but don't "feel", with plots and analogies.
---
# Intuition

The learner can often do the math but it doesn't feel real. Make it something they can see and predict.

- Ask what specifically feels unintuitive (one question), unless it's obvious.
- Find the **picture**: a geometric view (vectors from poles/zeros to $j\omega$, rotating phasors, the s-plane mapping, spectra sliding under a window), a physical system (mass-spring, RC charging, a shower with delayed hot water for dead time), or a limiting case that makes it obvious.
- **Show it**: use run_python to plot the thing as a parameter changes (several curves on one plot, or a small grid). Look at the figure before describing it.
- Make them **predict** first: "If I double the damping, what happens to this curve?" Then show.
- Tie it back to the formula: which term in the equation is the thing they just saw?
- One check where the intuition, not the formula, gives the answer quickly. `record_learning`.
