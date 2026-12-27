# Model changes

When the loop's models changed, and what its numbers were just before, so a later shift can be
traced to the change or ruled out. Newest first. Each change has an annotated git tag on its
commit, whose message records when the loop restarted on it.

## 2026-12-21: Opus 5.5 and Sonnet 5.5 to 5.6

Tag `models-5.6-2026-12-21` (`git show models-5.6-2026-12-21` gives the restart time and epoch).

- **Sonnet 5.6:** implementer, lead workers, regression, requirements, digest.
- **Opus 5.6:** triage, lead, reviewer, curator, implementer escalation (set in the live loop's
  `logs/loop.settings`), the escalation delegate, curate, retro, and both bench judges.
- **Unchanged:** the live tester, on `claude-fable-5-2` since 2026-12-17. Effort levels.
- The delegate was not replayed on 5.6. Bench rows judged from here on are judged by Opus 5.6, so
  don't compare their scores directly with older rows. `bench/results/tester.jsonl` doesn't
  record the judge's model; tell them apart by `at`.

**The 14 days before** (to epoch 1797887253, from `logs/spend.tsv`). The tester's row mixes Opus 5.5 and
Fable.

| role | sessions | median $ | mean $ | p90 $ | issues | issues with 2+ sessions |
|---|---|---|---|---|---|---|
| lead | 366 | 0.95 | 1.51 | 3.27 | 199 | 103 (52%) |
| tester | 359 | 0.96 | 1.48 | 3.40 | 184 | 85 (46%) |
| reviewer | 184 | 0.31 | 0.31 | 0.54 | 129 | 41 (32%) |
| implementer | 135 | 0.21 | 0.41 | 0.63 | 65 | 24 (37%) |
| bench | 108 | 0.81 | 1.35 | 2.66 | 0 | - |
| curator | 98 | 0.32 | 0.34 | 0.48 | 0 | - |
| delegate | 83 | 0.28 | 0.31 | 0.46 | 59 | 10 (17%) |
| regression | 53 | 0.31 | 0.72 | 1.82 | 0 | - |
| regression-mini-ai | 29 | 0.27 | 0.31 | 0.59 | 0 | - |
| regression-minid | 8 | 0.31 | 0.29 | 0.44 | 0 | - |
| curate | 4 | 1.36 | 1.38 | 1.64 | 0 | - |
| retro | 2 | 1.34 | 1.34 | 1.69 | 0 | - |

To compare, in the loop's checkout, with the tag's epoch:

```sh
scripts/model-shift.py <epoch> 14     # the 14 days after
scripts/model-shift.py <epoch> -14    # the 14 days before
grep '\[audit\] WARNING' logs/loop.log | tail -40   # drift from the prompts shows up here
```

Bugs that surface later are the other half. Since 2026-12-27 a fix's hand-off comment carries
`introduced-by: #<issue> <commit>` (or `unknown`), and `logs/spend.tsv` has each session's model
as its last field, so a later bug can be traced to the models that worked on the issue behind it
(harnest#596). Give both windows the same time for bugs to surface before comparing them.

A second session on one issue is often normal (a stage's design, build and close-out; a verify
after a hand-back), so read that column as a change from the baseline, not as a failure rate.
The mix of work moves these numbers too: check that both windows hold similar issues before
blaming the model.
