---
id: safety
title: Safety and preservation
kind: safety
summary: Constraints every change must respect, frozen paths, data rules and who approves risky plans.
tags: [safety, constraints]
updated: {{date}}
---
# Safety and preservation

<!-- This single `safety` entry is always part of a pack and is rendered into the project context file.
     Every fact below becomes a constraint of the task envelopes. -->

## Constraints

- [SAFE-1] <FILL: a rule that must hold for every change, for example "no production data in tests">

## Frozen paths

<!-- One path per bullet, in backticks: `- \`vendor/\``. Roles never edit these paths. -->

- <FILL: a generated, vendored or protected path>

## Secrets and data

- [SAFE-2] Never put credentials or unmasked personal data in a prompt, a handoff or this Memory Bank.

## Approvers

- [SAFE-3] <FILL: people or roles who approve HIGH-risk plans, or "one human acknowledges each trigger">
