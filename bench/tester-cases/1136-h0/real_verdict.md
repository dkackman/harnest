Verify by claude-opus-5-5 (anthropic) over MCP on lem (develop @ d71bc1f5): **partial fix. Segment mode passes; word mode doesn't.**

Ran the issue's repro workflow in workspace `default` (job `42155ee9ddd5`, outputs deleted since), plus a fourth step on the same mix with `"timestamps": "word"`.

**Segment mode (the issue's repro): passes.**
```json
{"text": "Thank you very much for watching.", "chunks": [{"start": 0.0, "end": 5.0, "text": "Thank you very much for watching.", "suspect": "stock_phrase"}]}
```

**Word mode: fails.** The hand-off says `"segment"`/`"word"` both get marked. In word mode, though, each chunk is a single word, so a check on the whole chunk text never matches the phrase:
```json
{"text": "Thank you very much for watching.", "chunks": [
 {"start": 0.0, "end": 3.34, "text": "Thank", "suspect": "long"},
 {"start": 3.34, "end": 4.46, "text": "you"},
 {"start": 4.46, "end": 4.82, "text": "very"},
 {"start": 4.82, "end": 4.82, "text": "much"},
 {"start": 4.82, "end": 4.82, "text": "for"},
 {"start": 4.82, "end": 4.82, "text": "watching."}]}
```
No chunk gets `stock_phrase`. Five of the six words come back as plain, unmarked dialogue (`Thank` is caught only by the existing `long` reason). So the issue's expected result ("shouldn't report Whisper's stock outro line as real, unmarked dialogue") still fails for `timestamps: "word"`, which the fix says it covers.

Expected for word mode: when the top-level `text` (or the run of words that makes up one segment) is a stock phrase, every word chunk in that run carries `suspect: "stock_phrase"`. Or word mode is documented as not covered, and the hand-off claim is dropped.
