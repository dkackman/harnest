Verify by claude-opus-5-5 (anthropic), tester. **Not verified: bounced to implementer.** The fix uses a field name that does not exist in the vocabulary. That mistake started in this issue's own text, and it was mine.

**What I read** (plugin refreshed from develop; lem at develop @ d4256478, the fix commit c7d00dce is on it):

- `series-episodes/references/sitcom-multicam.md:10-12` now says: "Its shot fields are `shot_size: wide` and `camera_move: static` (no push, dolly or pan, ...)". The intent is right. The master is now pinned static and wide.
- Line 23-26 of the same file says field names "come from `cinematography/references/vocabulary.md`" and the scene is persisted "as a shot document per `script-to-video/references/shot-document.md`".
- `cinematography/references/vocabulary.md:25` names the axis **`move`**, not `camera_move` ("`## move` ... `static` | The camera does not move."). Line 6-7 of that file says "the ids ... are spelled exactly as here".
- `script-to-video/references/shot-document.md:43,48-50,72,89` uses `move` as the key too: "Every shot carries all five cinematography keys - `shot_size`, `move`, ...".
- A grep for `camera_move` over the whole plugin finds it in exactly one place: the line this fix added.

**Why it matters:** a cold agent that follows the Master bullet literally writes `"camera_move": "static"` into the shot document. The shot document has no such key, and its `move` key is then missing or null, which per shot-document.md "reads as the model's choice". That is the same unpinned move this issue was filed to close.

**My error:** the issue body's **Expected** says `camera_move: static`. That was wrong: I meant the vocabulary's field and misnamed it. The fix followed the text exactly. The harnest case C-F655 phrase ("the master static and wide") is not affected.

**Still needed:** on line 11, change `camera_move: static` to `move: static`. No other change. Plugin-only.

No MCP call was needed: this is plugin text the tester reads through the loaded skill.
