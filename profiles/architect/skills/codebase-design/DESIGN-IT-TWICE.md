# Design It Twice

When the user wants to explore alternative interfaces, design materially different options within the architecture task. Based on "Design It Twice" (Ousterhout): your first idea is unlikely to be the best.

Uses the vocabulary in [SKILL.md](SKILL.md): **module**, **interface**, **seam**, **adapter**, **leverage**.

## Process

### 1. Frame the problem space

Frame the problem space for the chosen candidate:

- The constraints any new interface would need to satisfy
- The dependencies it would rely on, and which category they fall into (see [DEEPENING.md](DEEPENING.md))
- A rough illustrative code sketch to ground the constraints, not a proposal, just a way to make the constraints concrete

Use the same constraints to compare all options.

### 2. Explore alternatives

Explore two or more materially different interfaces. Use the actual call paths, coupling details and dependencies as evidence. Give each option a different design objective, for example:

- Minimize the interface and maximize leverage per entry point.
- Support the required extension cases.
- Optimize for the most common caller.
- Use explicit adapters where a dependency genuinely varies.

Use [SKILL.md](SKILL.md) and the project's glossary for consistent terminology.

For each option record:

1. Interface (types, methods, params, plus invariants, ordering, error modes)
2. Usage example showing how callers use it
3. What the implementation hides behind the seam
4. Dependency strategy and adapters (see [DEEPENING.md](DEEPENING.md))
5. Trade-offs: where leverage is high, where it's thin

### 3. Present and compare

Present designs sequentially so the user can absorb each one, then compare them in prose. Contrast by **depth** (leverage at the interface), **locality** (where change concentrates), and **seam placement**.

After comparing, give your own recommendation: which design you think is strongest and why. If elements from different designs would combine well, propose a hybrid. Be opinionated: the user wants a strong read, not a menu.
