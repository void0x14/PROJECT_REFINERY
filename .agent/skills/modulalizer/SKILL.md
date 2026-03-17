---
name: modulalizer
description: Plans a reusable, phased modularization strategy for any codebase. Use when the user asks to modularize, split a monolith, design module boundaries, or invoke /modulalizer.
---

# Modulalizer

Use this skill to turn a messy or tightly coupled codebase into a realistic modularization plan without jumping straight into implementation.

This skill is reusable across projects. It should not output generic folder shuffling or framework-shaped boilerplate. Every recommendation must be justified by the actual codebase.

## Quick Flow

1. Clarify the modularization goal, constraints, and what must stay stable.
2. Perform a lightweight diagnosis first if one has not already been produced in the current turn.
3. Identify candidate boundaries:
   - entrypoints
   - domain logic
   - state and persistence
   - side effects such as filesystem, network, subprocesses, framework glue, UI
4. Compare at least 2 structurally different decomposition approaches when tradeoffs are real:
   - package by layer
   - package by feature
   - hybrid
5. Recommend one target architecture and explain why the others should not be chosen here.
6. Produce a phased migration plan that preserves behavior before redesigning internals.
7. End with verification and rollback guidance.

## Output Format

```markdown
## Modulalizer: [Topic]

### Context
- Goal: ...
- Constraints: ...
- Must Stay Stable: ...

### Diagnosis Summary
- Architecture shape: ...
- Main hotspots: ...
- Stable seams: ...

### Option A: [Name]
Summary: ...
Pros:
- ...
Cons:
- ...
Best when:
- ...
Effort: Low | Medium | High
Risk: Low | Medium | High
Reversibility: Low | Medium | High

### Option B: [Name]
...

### Option C: [Name]
...

## Recommended Architecture
- Module boundaries: ...
- Dependency direction: ...
- Why this over the other options: ...

## Migration Phases
### Phase 1: ...
- ...

### Phase 2: ...
- ...

## Verification
- Tests or checks to add before moving code: ...
- How to confirm behavior is preserved: ...
- Rollback strategy: ...

## Next Step
- [Single next action]
```

## Guardrails

- Do not start coding unless the user explicitly asks for implementation.
- Do not recommend a directory tree unless each top-level module has a clear responsibility and dependency direction.
- Do not propose a rewrite by default. Prefer extraction of pure logic and seam creation first.
- Preserve the current public surface first:
  examples: CLI flags, API contracts, config files, database schema, output locations
- Call out where recommendations are evidence-based versus inferred.
- If the codebase is already reasonably modular, recommend smaller corrections instead of a grand rewrite.
- Avoid fake specificity such as `/src/components` or `/utils` unless the project actually justifies those modules.

## Selective Reading

- Read architecture or style references only when the codebase or user constraints make the tradeoff non-obvious.
- If the user asks for root-cause analysis before planning, use `diagnose-codebase` first or perform the same diagnosis steps inline.

## Anti-Patterns

- Moving files into more folders without reducing coupling.
- Confusing infrastructure code with domain logic.
- Recommending package-by-feature only because it sounds modern.
- Ignoring tests, verification, migration risk, or rollback.
- Treating all monoliths as rewrite candidates.
