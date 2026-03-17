# Dynamic Question Generation

Use this reference when the brainstorm request is under-specified and the missing answers would change the recommended option.

## Contents

- Core principles
- Question generation algorithm
- Domain-specific question banks
- Dynamic question template
- Iterative questioning
- Principles recap

> **PRINCIPLE:** Questions are not for generic data gathering. Use them to reveal architectural consequences that affect cost, complexity, scale, or timeline.

## Core Principles

### 1. Questions Reveal Consequences

Bad question:

```markdown
What authentication method?
```

Good question:

```markdown
Should users sign up with email/password or social login?

Impact:
- Email/password requires password reset, hashing, and optional 2FA flows.
- Social login requires OAuth providers and account mapping.

Tradeoff: control vs. development speed vs. user friction.
```

### 2. Context Before Content

Identify the request context first:

| Context | Question Focus |
|---------|----------------|
| Greenfield | Foundation decisions such as stack, hosting, scale |
| Feature addition | Integration points, existing patterns, breaking changes |
| Refactor | Why refactor, what is broken, expected improvement |
| Debug | Symptoms, root cause, reproduction path |

### 3. Minimum Viable Questions

Ask only questions that eliminate an implementation fork.

Before:

```text
Path A: 5 minutes
Path B: 15 minutes
Path C: 1 hour
```

After one good question:

```text
Path confirmed: choose one path and proceed
```

If a question does not narrow the path, delete it.

### 4. Questions Generate Data, Not Assumptions

Bad:

```markdown
User probably wants Stripe.
```

Good:

```markdown
Which payment provider fits this project best?

Stripe: strong docs, US-centric
LemonSqueezy: merchant of record, simpler tax handling
Paddle: enterprise-friendly, more pricing complexity
```

## Question Generation Algorithm

```text
1. Parse request:
   - domain
   - explicit and implied features
   - scale indicators
2. Identify decision points:
   - blocking
   - high leverage
   - deferrable
3. Generate questions by priority:
   - P0 blocking
   - P1 high leverage
   - P2 medium leverage
   - P3 nice to have
4. Format each question:
   - what
   - why
   - options
   - default
```

## Domain-Specific Question Banks

### E-Commerce

| Question | Why It Matters | Trade-offs |
|----------|----------------|------------|
| Single or multi-vendor? | Multi-vendor requires commissions, dashboards, split payments | Revenue vs. complexity |
| Inventory tracking? | Needs stock tables, reservation logic, alerts | Accuracy vs. delivery time |
| Digital or physical products? | Physical products need shipping flows | Features vs. build scope |
| Subscription or one-time? | Subscription needs recurring billing and dunning | Recurring revenue vs. complexity |

### Authentication

| Question | Why It Matters | Trade-offs |
|----------|----------------|------------|
| Social login needed? | Changes auth provider setup and UX | Convenience vs. control |
| Role-based permissions? | Requires RBAC model and policy checks | Security vs. implementation cost |
| 2FA required? | Adds TOTP or SMS flows and recovery | Security vs. friction |
| Email verification? | Needs token and mail delivery logic | Trust vs. sign-up speed |

### Real-Time

| Question | Why It Matters | Trade-offs |
|----------|----------------|------------|
| WebSocket or polling? | Affects infra and latency | Simplicity vs. responsiveness |
| Expected concurrent users? | Determines scaling path | Cost vs. readiness |
| Message persistence? | Requires storage and history pagination | UX vs. storage cost |
| Ephemeral or durable? | Changes when writes happen | Reliability vs. latency |

### Content / CMS

| Question | Why It Matters | Trade-offs |
|----------|----------------|------------|
| Rich text or Markdown? | Rich text needs sanitization and editor support | UX vs. simplicity |
| Draft/publish workflow? | Needs status model and scheduling | Control vs. complexity |
| Media handling? | Needs uploads, storage, optimization | Capability vs. build time |
| Multi-language? | Requires i18n data model and fallback logic | Reach vs. complexity |

## Dynamic Question Template

```markdown
Based on your request for [DOMAIN] [FEATURE]:

## CRITICAL (Blocking Decisions)

### 1. **[DECISION POINT]**

**Question:** [Clear, specific question]

**Why This Matters:**
- [Architectural consequence]
- [Affects: cost / complexity / timeline / scale]

**Options:**
| Option | Pros | Cons | Best For |
|--------|------|------|----------|
| A | [Advantage] | [Disadvantage] | [Use case] |
| B | [Advantage] | [Disadvantage] | [Use case] |

**If Not Specified:** [Default choice + rationale]
```

## Iterative Questioning

### First Pass

Ask 3 to 5 blocking questions. Do not proceed without enough answers to remove ambiguity.

### Second Pass

After initial implementation direction is clear, ask follow-up questions only when new consequences appear.

### Third Pass

When functionality works, ask optimization questions only if they materially affect maintainability or performance.

## Example: Instagram Clone

Example blocking decisions:

1. Photo storage strategy
2. Feed algorithm choice
3. Authentication approach

Example high-leverage decisions:

4. Real-time notifications
5. Media processing path

Example deferrable decisions:

6. Video or reels support
7. Direct messaging

## Principles Recap

1. Every question must map to an implementation decision.
2. Show tradeoffs, not just choices.
3. Prioritize blocking decisions first.
4. Provide defaults so work can continue when appropriate.
5. Stay domain-aware.
6. Ask more questions only when new implementation forks appear.
