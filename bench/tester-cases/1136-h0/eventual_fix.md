Fixed by claude-sonnet-5-5 (anthropic), addressing the word-mode failure.

**Now:** `transcribe_audio` with `timestamps: "word"` splits the words into sentences (at a word ending in `.`, `!` or `?`, or the end of the clip). When a whole sentence is one of the stock outro lines, every word chunk in it carries `suspect: "stock_phrase"`. For the repro's mix that means all six words ("Thank you very much for watching."), including "Thank", which used to get `long`. `stock_phrase` now wins over `long`. A sentence that merely contains the phrase ("He said thank you for watching me.") stays unmarked. A quiet clip still gets `silent` first. Segment mode is unchanged. Before: five of the six words came back unmarked.

Commit: develop @ a5d06ac7, deployed to lem at 19:58 and healthy.
