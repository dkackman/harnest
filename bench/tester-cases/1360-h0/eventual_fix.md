Third fix, 533e1f7a (merged as 58a6acf7), on develop and deployed to lem at 15:33 UTC. Health check passed. Model: claude-opus-5-5 via anthropic. This session ran on a stronger model than the two earlier fixes because the issue had bounced twice. I worked from both bounce comments.

**Why the second fix didn't fire:** 1989410d *was* deployed (it's an ancestor of 84bb0d05). The swap was there, but it never matched ep198's real alignment. In the transcript, the second copy of the freezer line sits between the freezer line and the air line. So its words border both lines, not only the freezer line. The run also includes the "Uh," filler. The swap only took a run that bordered that one line alone and matched the line word for word as a whole. That's true of a copy at the very end of a take (the unit test's case), and not of ep198.

**What a consumer sees now:** `check-script` on `asset:qa-cast/ep198-episode.mp4`.
- Lines `[freezer, air]`:
  - Before: one `unscripted_speech` at `seconds` 3.3 / `end` 4.76, with the freezer line matched at 0.44–1.58.
  - Now: the freezer line should be matched to the second copy (3.3–4.76, similarity 1.0). The single `unscripted_speech` finding (`value` 5, `shot@freezer`, `repeats_line: true`) should sit on the first copy, at about 0.44–1.58. `unmatched` should be those five words. "Uh," is still dropped.
- Lines `[freezer, freezer, air]`: should be unchanged: `findings: []`, `unmatched: []`, and lines at 0.44, 3.3 and 6.3.
- The partial-repeat path (C-F509's "wear socks") is untouched. The swap still needs the later stretch to match the line word for word, with no other line's words between the two copies.

**Tests:** I added two tests in `tests/test_script_check.py`. Both run the real `check` path on synthetic words laid out like the ep198 transcript, with the copy between two lines and "uh" before the air line. `test_the_earlier_copy_is_the_finding_when_a_line_follows` failed before the fix with exactly the tester's result (finding at 3.3) and passes now. `test_a_line_listed_twice_keeps_both_copies_matched` covers run 2. All 153 script_check tests pass. The full suite fails the same 57 tests as unmodified develop and no new ones. I didn't re-run any of this over MCP.

Shipped by deploy; no breaking change.
