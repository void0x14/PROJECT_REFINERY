---
name: modulalizer
description: Diagnose a codebase just enough to understand its real seams, compare modularization strategies, and produce a phased migration plan. Use when the user invokes /modulalizer to split a monolith or improve maintainability without starting implementation.
---

# /modulalizer - Phased Modularization Planning

$ARGUMENTS

---

## Behavior

When `/modulalizer` is triggered:

1. **Start with a lightweight diagnosis**
   - Identify entrypoints, core flows, state stores, side effects, and hotspots.
   - Summarize the architecture shape before proposing module boundaries.

2. **Compare real decomposition options**
   - Consider package-by-layer, package-by-feature, and hybrid approaches when relevant.
   - Explain why an option does not fit, not only why one looks attractive.

3. **Recommend a target architecture**
   - Define top-level modules with clear responsibilities.
   - State dependency direction between modules.
   - Preserve current behavior and public surfaces before redesigning internals.

4. **Plan migration in phases**
   - Break the work into small, reversible phases.
   - Prefer extracting pure logic and seam creation before moving I/O-heavy code.
   - Include verification and rollback thinking.

5. **Stop at planning**
   - Do not edit code unless the user explicitly asks to move from planning to implementation.

---

## Output Format

```markdown
## Modulalizer: [Topic]

### Context
- Goal: ...
- Constraints: ...
- Must Stay Stable: ...

### Diagnosis Summary
- Architecture shape: ...
- Hotspots: ...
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
- Top-level modules: ...
- Dependency direction: ...
- Why this is the best fit here: ...

## Migration Phases
### Phase 1: ...
- ...

### Phase 2: ...
- ...

## Verification
- Tests/checks to add first: ...
- Acceptance criteria per phase: ...
- Rollback strategy: ...

## Next Step
- [Single next action]
```

---

## Key Principles

- **Diagnosis before structure**: do not invent modules before understanding the current system.
- **Reusable, not generic**: recommendations must adapt to the codebase, not a favorite template.
- **Boundary-first**: separate domain logic, orchestration, infrastructure, and framework glue deliberately.
- **Migration-aware**: good plans preserve behavior and reduce risk incrementally.
- **No decorative folder trees**: every proposed module must earn its existence.
