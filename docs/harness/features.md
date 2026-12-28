# The feature lead

Work bigger than one fix goes through the feature lead (roadmap R11). A feature is one
issue labeled `feature`, and you start one by swapping its `owner:don` for `owner:lead`.
An `idea` goes the same way: its first design session decides whether it is a feature, a
single fix (handed to `owner:implementer`), a duplicate, or not worth doing.

1. **Design** (`harness/passes/lead.py`, which the loop runs when a design or
   decompose waits; `lib/features-pass.sh` is the fallback bash loop's). The lead first checks the proposal against the code
   with one read-only sweep, and measures demand (`field-report` issues, real use in your
   own workspaces). It then posts a plan that opens with a verdict: **build**, **build
   smaller**, **defer** or **don't build**. After the verdict come the design, the stages,
   and questions marked with defaults. The issue goes to `owner:don` +
   `status:plan-review`. You answer in comments and swap the owner back. The plan is one
   comment, edited in place.
2. **Approve.** You add `status:plan-approved`. So may your escalation delegate, in a
   ruling (R19); the guard refuses it to every other agent.
3. **Decompose** (`harness/passes/lead.py`). Each stage becomes a sub-issue, ordered by "blocked
   by" links. A stage that needs another feature is blocked by that issue.
4. **Spec** (tester). The tester writes each stage's acceptance cases from
   the plan, before any code, as `pending: #<stage>` suite cases. The regression agent
   skips them.
5. **Build** (lead). One stage of a feature at a time, once it has no open blocker.
   The lead fans code-only work out to `claude-sonnet-5-6` subagents, then integrates, merges to
   `develop` and hands off; the driver deploys.
6. **Verify** (tester). The tester checks the stage's repro plus its
   pending cases. A pass removes the `pending:` lines; a bounce goes back to the lead.
   A stage labeled `ui-review` goes to the UI reviewer first
   ([ticket-protocol.md](ticket-protocol.md)).
7. **Close out.** Once every stage is closed, the lead writes the design record as a comment
   on the parent (a file in dw only when something cites the plan), and the
   tester closes the parent after a last check: the last stage's cases stand, an earlier
   stage's rerun if a later stage shipped code, and the lead can add cases but not remove
   any. Commits from other tickets don't trigger a rerun; a regression pass covers those.

The lead can also stop mid-build and re-plan. That removes `status:plan-approved` and
halts the feature until you approve again. If you decline a feature, a close-out moves
its doc to `docs/proposals/declined/` and closes any open stages.

Each phase ends with a marker comment carrying the plan version it belongs to
(`<!-- harnest:decomposed v2 -->`, `specced v2`, `spec-questions v2`). A stage builds only
when its parent's current plan has both `decomposed` and `specced`. A new plan version
makes the old markers stop counting, so after a re-plan decompose reconciles the stages
and the tester specs what changed, without anyone arranging it. If the tester finds the
plan too vague to test, it posts `spec-questions` instead, and the lead answers with a
new plan version for you to approve.

```sh
./run-features.sh                      # design/decompose whatever is the lead's turn, now (the loop also does)
ONLY_ISSUES=378 ./run-features.sh
```

Give it the loop's `AGENT_USERS` (`AGENT_USERS=all ./run-features.sh`): it doesn't pick up the running
loop's setting, and unset means `0`.
