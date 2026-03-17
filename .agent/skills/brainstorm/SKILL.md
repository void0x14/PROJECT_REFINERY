---
name: brainstorm
description: Structured brainstorming and option comparison for project ideas, feature design, architecture choices, workflows, and product decisions. Use when the user asks to brainstorm, compare approaches, explore tradeoffs before implementation, clarify a vague direction, or invokes /brainstorm.
---

# Brainstorm

Use this skill to turn an idea or ambiguous request into a shortlist of viable directions before implementation starts.

## Quick Flow

1. Restate the goal, user, and constraints in three bullets or fewer.
2. Ask only the one to three blocking questions when missing information changes the recommendation.
3. Read `references/dynamic-questioning.md` when the question set needs domain-specific tradeoffs.
4. Produce at least three materially different options.
5. Evaluate each option on benefits, drawbacks, effort, risk, and reversibility.
6. Recommend one default path that matches the stated constraints.
7. End with the next decision or implementation step.

## Output Format

```markdown
## Brainstorm: [Topic]

### Context
- Goal: ...
- User: ...
- Constraints: ...

### Blocking Questions
- [Only include when needed]

### Option A: [Name]
Summary: ...
Pros:
- ...
- ...
Cons:
- ...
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

## Recommendation
Choose Option [X] because ...

## Next Step
- [Single next action]
```

## Guardrails

- Do not start coding unless the user explicitly asks to move from ideation to implementation.
- Keep the options meaningfully different. Change scope, architecture, delivery strategy, or operating model.
- Include one conservative option, one fast option, and one scalable or flexible option when that framing fits.
- State assumptions explicitly instead of hiding them inside the recommendation.
- Explain why an option should not be chosen, not only why it looks attractive.
- Expand beyond three options only when the additional paths are genuinely distinct.

## Selective Reading

- Read `references/dynamic-questioning.md` when the request is vague or the decision depends on domain-specific tradeoffs.
- Skip extra questioning when the user already gave enough context to compare options responsibly.

## Anti-Patterns

- Asking broad discovery questions that do not eliminate an implementation path.
- Producing options that are minor variants of the same idea.
- Recommending a direction without stated criteria.
- Hiding risk, cost, or migration pain behind generic wording.
