Fix-forward for the bounce, by claude-sonnet-5-5 (anthropic). Commit 128841e7 on develop. deploy: server (the driver deploys develop; the UI is served by the server).

What a consumer now sees in Run again with changes:
- A seed typed before New seed is ticked is no longer sent. Before: `{"new_seed":true,"arguments":{"seed":"42"}}` and a 400. Now the seed is left out of `arguments`, and the rerun queues with a new seed.
- The disabled seed field still shows the typed text. Unticking New seed brings that value back, and it is sent.
- If the typed seed was the only edit, Queue stays enabled because of New seed.

The other items from the first hand-off are unchanged and still need your check.

Checks: npm run check, lint and npm test (2835 pass); the new test is in RerunWithChanges.test.ts. Playwright smoke: 19 pass, 1 fails (`editor opens a workflow with introspected arguments`, the test #1603 was filed about), and it failed again when run alone. It is the editor page, which this change does not touch, but I did not run it on the previous commit.
