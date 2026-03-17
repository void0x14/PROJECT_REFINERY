---
name: brainstorm
description: Structured brainstorming for projects and features. Explore multiple options before implementation. Use when the user invokes /brainstorm to compare approaches, surface tradeoffs, and recommend a direction without writing code.
---

# /brainstorm - Structured Idea Exploration

$ARGUMENTS

---

## Behavior

When `/brainstorm` is triggered:

1. **Understand the goal**
   - Restate the goal, user, and constraints
   - Ask up to 3 blocking questions only if they change the recommendation

2. **Generate options**
   - Provide at least 3 different approaches
   - Keep them materially different
   - Include tradeoffs, effort, risk, and reversibility

3. **Compare and recommend**
   - Summarize tradeoffs
   - Give one recommended direction with reasoning
   - End with the next useful step

---

## Output Format

```markdown
## Brainstorm: [Topic]

### Context
- Goal: [brief problem statement]
- User: [who this is for]
- Constraints: [time, scale, budget, stack, etc.]

### Blocking Questions
- [Only if needed]

### Option A: [Name]
Summary: [Description]

Pros:
- [benefit 1]
- [benefit 2]

Cons:
- [drawback 1]
- [drawback 2]

Best when:
- [use case]
Effort: Low | Medium | High
Risk: Low | Medium | High
Reversibility: Low | Medium | High

### Option B: [Name]
Summary: [Description]

Pros:
- [benefit 1]

Cons:
- [drawback 1]
- [drawback 2]

Best when:
- [use case]
Effort: Low | Medium | High
Risk: Low | Medium | High
Reversibility: Low | Medium | High

### Option C: [Name]
Summary: [Description]

Pros:
- [benefit 1]

Cons:
- [drawback 1]

Best when:
- [use case]
Effort: Low | Medium | High
Risk: Low | Medium | High
Reversibility: Low | Medium | High

## Recommendation

**Option [X]** because [reasoning].

## Next Step

- [What to decide or prototype next]
```

---

## Examples

```text
/brainstorm authentication system
/brainstorm state management for complex form
/brainstorm database schema for social app
/brainstorm caching strategy
```

---

## Key Principles

- **No code** - this is about ideas, not implementation
- **Visual when helpful** - use diagrams for architecture
- **Honest tradeoffs** - do not hide complexity
- **Ask only blocking questions** - avoid generic discovery prompts
- **Defer to user** - present options, then help choose
