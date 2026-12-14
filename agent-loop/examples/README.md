# examples/demo-project

A real run of the whole loop (Memory Bank → agent-workflow → Evaluator–Optimizer, orchestrated; two iterations; accepted and closed). It is the output of the integration test `skills/wfx/tests/test_integration_loop.py`; the walkthrough is [INTEGRATED_LOOP_EXAMPLE.md](../INTEGRATED_LOOP_EXAMPLE.md).

- Everything `wf` and `wfx` wrote is real tool output.
- The briefs, prompts, plans, step reports and reviews are written by the test fixture as deterministic stand-ins for the language-model roles.
- Digests are over raw bytes: do not edit, re-save or let git convert the line endings of any file here (the suite's `.gitattributes` marks this folder as binary-safe). Every run of the tests copies this folder to a scratch location and validates it with the real `wf validate --check-files` and with `wfx validate`.

Look at: `WORKFLOW_HANDOFFS/demo/context/kb-pack.r1.md` (the frozen context), `orchestration/request.r1.md` (the optimized request), `reflection/dossier.r1.md` and `review.r1.json` (what the Evaluator read and wrote), `reflection/change-seed.r1.md` (the input of the change path), `context/proposals/` and `memory-bank/decisions/` (how the Memory Bank learned), and `orchestration/events/` (the human decisions).
