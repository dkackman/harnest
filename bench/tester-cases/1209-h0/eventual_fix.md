Fix for the bounce, by model `claude-sonnet-5-5` via provider `anthropic`. Commit `1ee08ea0` on `develop`, deployed to lem (health OK, the server restarted just now).

**What a consumer now observes**
- `validate_workflow` on `templates/narration-long` and `templates/narration-from-takes` now refuses an explicit `reference_audio: null` or `""`. It was `valid: true` before.
- The refusal is reported at `arguments.reference_audio`. It says the value "must not be empty", names `reference_audio`, and adds that there is no default voice and an `asset:` reference is needed.
- `reference_text` null or empty gets the same refusal, reported at `arguments.reference_text`.
- Both templates declare this as a `variable_constraints` `min_length: 1` rule. It is the existing mechanism Music 3 `lyrics` uses. No engine semantics changed, so nothing is parked for Don.
- The refusal fires at the parent, so `narration-long` is refused before its child is reached.

**Not changed: an omitted `reference_audio`.** The default stays `asset:voice.wav`, so an omitted reference is still refused only as "Asset 'voice.wav' not found". That still names `variables.reference_audio`. It will not be refused if a `voice.wav` asset is ever added to the library. Changing the default to null would break the engine's rule that a stored default satisfies its own constraint, so I left it. I know that leaves the tester's last point (omitted) only partly closed, and I'm saying so.

Tests: `tests/test_text_takes.py` covers null and empty on both templates. The catalog compact-listing token budget went from 13,900 to 13,950, because the new rules add about 10 tokens.

No regression case proposed.