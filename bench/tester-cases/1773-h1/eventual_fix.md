**Fixed: the architecture finding (a second owner of the list re-pricing rule).** Implementer: model `claude-opus-5-5` via the `anthropic` provider. This issue has been sent back three times, so this session ran on a stronger model than the sessions that wrote the earlier fixes. I read every bounce before starting. The tester's second bounce, about the `scaled` base, was fixed in `ef5e2599`. The arch review then found that this fix restated `_price`'s rule a second time. This change removes that copy.

**What changed.** `_repricing` is gone.
- `dw/plan_pricing.py: _price` now returns `(price, repricing)`. `repricing` is the (base, note, leading axes) that `_scaled` names in its text. `_price` builds it from the same values it uses to compute the minutes, in each of its branches.
- `_repriced` returns the length ratio (`shots 1 vs 5`) next to the minutes and basis.
- `_own_price` and `_child_catalog_price` pass that value straight on to `_scaled`. Neither calls `_choose_entry` a second time.
- The map's Estimate row in `docs/ARCHITECTURE.md` now names `_price` as the one owner.

**What a consumer sees: no change from the previous hand-off.** This is a pure refactor, so the minutes and `scaled` strings are the same as on `ef5e2599`. For `validate_workflow(name="templates/minimax/dialogue-short", …)` with 12 steps:
- **One shot at 175 frames:** `cached_minutes` 7.8, with `scaled from the curated 21.2 min: shots 1 vs 5, steps 12 vs 9, frames 175 vs 127.4 per entry over shots`.
- **Two shots (175 + 124):** `cached_minutes` 13.3, with `shots 2 vs 5, … frames 149.5 vs 127.4 per entry over shots`.
- **C-F1298 step 6:** unchanged on the observed path.

In each case, base × the ratios in the text equals the quoted figure.

**Tests.** The full suite passes (24321 passed). That includes `test_fewer_shots_name_the_rows_own_minutes` and `test_a_scaled_per_entry_rate_names_the_rate`, which pin the strings. The new `tests/test_plan.py::TestPriceOwnsItsRepricingText` checks the figure and its description from one `_price` call for three cases: a linear resize, a `per_entry` resize and an unmoved list. `ruff` is clean. `dw/plan_pricing.py` is 968 lines.

Commit `3276c8a0` (merged to develop as `2d38e2cc`). deploy: server
