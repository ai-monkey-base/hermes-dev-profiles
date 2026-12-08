---
name: grilling
description: Stress-test a plan or decision on request. Check facts in the repository and resolve the choices that affect the outcome.
---

Map unresolved decisions that affect the outcome as a **design tree**. Include decisions already settled by the task.

Work the tree in **rounds**. The **frontier** is the set of decisions whose prerequisites are already settled. In chat, group related questions whose answers are needed now. On a Kanban card, put the next blocking decision in `kanban_block` with `kind: needs_input` and continue on the same card after the owner answers.

Format a round like so:

```
❓ **Q1** - **<question title>**: <question body, might be multiple paragraphs, including multiple choices>

➡️ <your recommended answer>

---

❓ **Q2** - **<question title>**: <question body, might be multiple paragraphs, including multiple choices>

➡️ <your recommended answer>
```

Word each question so "yes" accepts your recommended answer.

Each round the user answers reshapes the tree: settled decisions push the frontier outward and unblock questions that depended on them. Recompute the frontier and ask the next round. A question whose answer depends on another question still open in this round belongs to a _later_ round, not this one.

Find facts with the role's existing read tools in the working copy. Give the owner the choices that need their decision and the consequences of each.

Finish by recording the agreed decisions and the evidence behind them. Treat decisions already accepted in the task as settled.
