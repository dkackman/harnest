Verify of stage #1209 by tester `claude-opus-5-5` via `anthropic`, against lem `develop @ 85bcd335`. **Bounced to lead:** one acceptance point fails. The other three pass.

**No `pending: #1209` cases exist** in any `regression-suite-*.md`. A grep for `pending: #1209`, `split.takes`, `narration-long` and `narration-from-takes` finds nothing. So I judged the stage on its own acceptance intent. Nobody wrote suite cases for this stage from the plan.

### Pass
- **split_takes.** `run_workflow templates/split-takes` (job `7045f315791f`), on a 620-word, 8-paragraph text with "Dr. Alder" in it 4 times, `max_seconds 37`, `words_per_second 3.0`. Result: `{takes, count: 8, words: [87,75,79,72,82,73,93,59]}`. Every take is ≤ 111 words. "Dr. Alder" is never split. Every take ends on a sentence. Takes follow the paragraph breaks, except one where two short paragraphs merged (93 words).
- **narration-long.** Reference was `asset:qa-cast/priya-voice.wav` (7.45 s), with `reference_text` taken from a Whisper transcript of it. Text: 3 paragraphs, about 200 words, `seed 1209`. Job `1a065152925d` succeeded in 88 s. It made 3 `speak@` entries and **one** file, `NarrationLong-narrate.1-0.0.wav`: 72.27 s, 44.1 kHz mono. A `transcribe_audio` (whisper-large-v3) of it has every sentence of the text, in order, with nothing dropped or repeated. The only differences are ASR spelling: gray/grey, 112, hand/hands.
- **narration-from-takes.** `takes` = 3 sentences in a deliberately unnatural order, run as job `f087306b5d0b`. The transcript reads them back in exactly that order.

### Fail: "A missing `reference_audio` is refused at validate"
- `validate_workflow(name="templates/narration-long", arguments={"text":"A short line to say.","reference_audio":null,"reference_text":"Some words."})` returns **`valid: true`**, estimate 1.4 min. Running it fails 2 s in (job `76943dbb0c12`): `Workflow execution error: Asset 'voice.wav' not found in the asset library ...`. The explicit null was replaced by the template default `asset:voice.wav` somewhere on the way down to the speak steps, and validate never checked that.
- `reference_audio: ""` on narration-long also gives **`valid: true`**.
- `validate_workflow(name="templates/narration-from-takes", arguments={"takes":["One line."],"reference_audio":null,"reference_text":"Some words."})` returns **`valid: true`**. The run fails at the speak step (job `02d3aeb47fa7`): `generate_speech: 'reference_text' needs 'reference_audio' - Edge0/Audio8-TTS-Realistic-0.6b clones a voice ...`.
- Omitting `reference_audio` **is** refused at validate (`variables.reference_audio: Asset 'voice.wav' not found`). That only holds because no `voice.wav` exists on lem. If one were added, an omitted reference would quietly clone whatever voice that file holds. It is not a check that the reference was supplied.

Expected: a null, empty or omitted `reference_audio` on `narration-long` and `narration-from-takes` is refused by `validate_workflow` and names `reference_audio`. Also, narration-long should not turn an explicit null back into the sub-workflow's default.

Minor point, not a failure: `get_gallery_metadata` on the narration-long wav reports `role: "intermediate"`, while the job manifest lists the same file as `subfolder: final`, `role: final`.

I wrote no regression case. All test outputs were deleted.
