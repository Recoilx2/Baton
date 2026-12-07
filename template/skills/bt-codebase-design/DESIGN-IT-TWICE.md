# Design It Twice

To explore alternative interfaces for a chosen candidate, run parallel sub-agents (Ousterhout: your first idea is unlikely to be the best). Vocabulary: [SKILL.md](SKILL.md).

1. **Frame the problem space** for the owner: the constraints any new interface must meet, the dependencies it relies on and their category ([DEEPENING.md](DEEPENING.md)), and a rough code sketch that makes the constraints concrete, not a proposal. Show it, then start step 2 at once; the owner reads while the sub-agents work.
2. **Spawn 3 or more fresh sub-agents**, each producing a **radically different** interface. Give each its own technical brief (coupling details, dependency category, what sits behind the seam), the architecture and `GLOSSARY.md` vocabulary, and a different constraint: minimise the interface (1-3 entry points); maximise flexibility; optimise the most common caller; ports and adapters for cross-seam dependencies. Each returns the interface (types, methods, invariants, ordering, error modes), a caller usage example, what the implementation hides, the dependency strategy and adapters, and trade-offs.
3. **Present one at a time, then compare** in prose by **depth**, **locality** and **seam placement**. Give your own recommendation, or a hybrid if elements combine well. Be opinionated; the owner wants a strong read, not a menu.
