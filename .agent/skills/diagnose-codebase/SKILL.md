---
name: diagnose-codebase
description: Diagnoses architecture, coupling, maintainability risks, and refactor seams in any codebase. Use when the user asks what is wrong with the structure, why it feels hard to maintain, or invokes /diagnose-codebase.
---

# Diagnose Codebase

Use this skill before refactoring when the real problem is not yet sharply defined. The job is to inspect the current system, identify what makes it hard to evolve, and point out the safest seams for change.

This skill must stay evidence-driven. It is not for generic advice dumps.

## Quick Flow

1. Read enough of the repository to identify:
   - entrypoints
   - major runtime paths
   - main state stores
   - side-effect boundaries
   - large or highly connected files
2. Describe the current architecture in plain terms.
3. Identify the highest-leverage maintainability risks with repo evidence.
4. Separate facts from inferences.
5. Highlight stable seams that can be extracted first.
6. End with the most useful next step:
   - keep diagnosing
   - move to `/modulalizer`
   - implement a narrow refactor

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
- [Boundary or extraction point]
- [Boundary or extraction point]

### Refactor Constraints
- Behaviors that should not change first: ...
- Risks to watch during refactor: ...

## Recommended Next Move
- [Single next action]
```

## Guardrails

- Do not prescribe a full modular architecture unless the user asks for planning. That belongs in `modulalizer`.
- Tie every finding to observed repo evidence when possible.
- Do not confuse code smell lists with diagnosis; prioritize only the highest-leverage issues.
- Call out missing tests or observability when they materially increase refactor risk.
- Prefer concrete maintainability problems over style opinions.

## Selective Reading

- Read extra references only if the project uses a framework or pattern whose constraints materially affect diagnosis.
- For very small projects, keep the diagnosis compact and focus on change blockers, not ceremony.

## Anti-Patterns

- Generic “use clean architecture” advice without evidence.
- Turning every large file into a finding if only one or two are actual hotspots.
- Suggesting new folders before identifying real boundaries.
- Mixing diagnosis with implementation steps.
