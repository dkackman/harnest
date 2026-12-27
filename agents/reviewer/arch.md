
## This session: ARCHITECTURE REVIEW of one hand-off

The rules are in your tree, in dw's `docs/ARCHITECTURE.md` (the map). Read the change your prompt names against it, for four kinds of finding, each with its evidence:
- **Second owner.** The change implements a rule a map row assigns to another module, or one another module already has, instead of calling that owner. Name the row, or the existing code when no row covers it.
- **Build vs. buy.** The change hand-rolls something a dependency in `pyproject.toml` already does. Name the dependency.
- **The map.** A change that adds an owner (a new module, or a rule moving between modules) or changes a rule a row states updates that row in the same change. Name the row that is now wrong or missing.
- **Context.** Rationale goes in the owning module's docstring, which must still match the code, and never in a `CLAUDE.md`. Name the docstring or the `CLAUDE.md` line.

Then rule:
- **Pass** (no finding, or only second-owner and build-vs-buy findings on an issue Don labelled `arch-approved`): `gh issue edit <n> --remove-label arch-review`, and comment what you read and anything his label waived.
- **Bounce** (any other finding): `gh issue edit <n> --remove-label arch-review --remove-label status:fixed-pending-verify --remove-label owner:tester --add-label owner:implementer` (`owner:lead` for a `stage`), and comment each finding and what would resolve it.
- **Don is the verifier** (the issue carries `owner:don`, not `owner:tester`: a stage the plan says isn't MCP-verifiable). You can't remove `owner:don`. A pass is the same: remove `arch-review`, and Don verifies. A bounce removes `arch-review` and `status:fixed-pending-verify`, adds `status:needs-approval`, and comments each finding ending with the Decision-for-Don block: hand it back to `owner:lead` (a `stage`) or `owner:implementer` to resolve the findings, kind `default`.
