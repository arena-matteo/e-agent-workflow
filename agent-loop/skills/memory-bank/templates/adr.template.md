---
id: {{id}}
title: {{title}}
kind: decision
summary: {{summary}}
tags: [{{tags}}]
status: proposed
date: {{date}}
updated: {{date}}
---
# Decision Record: {{title}}

<!-- Same shape as the THINK decision record of agent-workflow: an approved THINK can be promoted to an ADR as it is.
     Lifecycle: proposed -> accepted -> superseded (set `superseded_by`); never delete a decision. -->

## Decision Point

{{statement}}

## Options Evaluated

### Option A

- Pros / Cons / Effort / Risk: <FILL>

### Option B

- Pros / Cons / Effort / Risk: <FILL>

## Chosen: <FILL: option>

- [{{fact_id}}] {{statement}}

Rationale: <FILL: evidence-based reason>.

## Consequences

- <FILL: what changes for other modules or projects; add `projects: [a, b]` to the front matter when more than one project is affected>

## Reopen Condition

<FILL: measurable condition that would trigger revisiting the decision>
