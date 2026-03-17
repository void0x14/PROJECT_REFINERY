---
name: diagnose-codebase
description: Inspect a codebase, identify maintainability hotspots and coupling risks, and point out safe refactor seams before planning architecture changes. Use when the user invokes /diagnose-codebase to understand what is structurally wrong before choosing a refactor path.
---

# /diagnose-codebase - Architecture Diagnosis

$ARGUMENTS

---

## Behavior

When `/diagnose-codebase` is triggered:

1. **Map the current system**
   - Identify entrypoints, major flows, shared state, side effects, and highly connected files.

2. **Surface the highest-leverage issues**
   - Prioritize coupling, mixed responsibilities, hidden contracts, risky state transitions, and testing gaps.
   - Focus on issues that materially affect maintenance or refactoring cost.

3. **Separate facts from inferences**
   - Show evidence from the repository when possible.
   - Mark uncertain conclusions clearly.

4. **Highlight stable seams**
   - Point out the safest extraction boundaries or isolation points.

5. **Stop before architecture planning**
   - Recommend `/modulalizer` if the user wants a phased redesign after the diagnosis.

---

## Output Format

```markdown
## Diagnosis: [Topic]

### Context
- Goal: ...
- Constraints: ...

### Architecture Snapshot
- Entrypoints: ...
- Core flows: ...
- Main dependencies: ...
- Side-effect boundaries: ...

### Findings
#### Finding 1: [Short title]
Evidence:
- ...
Why it matters:
- ...
Impact: Low | Medium | High
Confidence: Low | Medium | High

#### Finding 2: ...

### Stable Seams
- ...

### Refactor Constraints
- Behaviors that should remain stable first: ...
- Risks that make refactoring harder: ...

## Recommended Next Move
- [Single next action]
```

---

## Key Principles

- **Evidence over vibes**: tie findings to actual code.
- **Prioritize leverage**: list the few issues that make everything else harder.
- **Keep planning separate**: diagnosis explains what is wrong; `modulalizer` decides how to restructure it.
- **Stay tool-agnostic**: work across languages and stacks unless the repo requires stack-specific reasoning.
