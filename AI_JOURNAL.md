# AI journal

## 2026-12-24 23:20 EST — commit 7896d0c1f0be5d33acf97deddadb8a6010391528

**Goal:** make the final check chain (tests, type check, duplication check, coverage, lint) check only the files the change added or modified, not the whole repo every time. When every changed file passes, that is accepted as the change passing CI.

- `planner`: Phase 5 is now "Verification chain on the changed files". The changed files come from `git status --porcelain`, untracked files included. Each check is scoped: tests are the touched test files plus those the runner ties to changed source (`--findRelatedTests`, `vitest related`); a type checker that can only run project-wide is run, but only errors in changed files are acted on; duplication counts only clones with a copy in a changed file; coverage covers only changed source files; lint covers only changed files. The plan names the scoped command for each step. Self-check wording updated to match.
- `implementer`: no longer knows about the check chain. Its rules say what it may run (lint on its own files, and a test unit's own test files) instead of listing the chain's checks and saying the orchestrator runs them. The description, which the orchestrator reads to dispatch it, now says "a failing test, a lint error" instead of naming the chain, and still says it is not for running the whole test suite or coverage.
- README diagram updated to match.

## 2026-12-24 20:41 EST — commit 63dca76a81dbd886ded65fa2694700d93ee00b50

**Goal:** stop the agents from adding too much code. Changes should add no new duplicate code wherever possible, and duplicates that already exist in code a change builds on should be cleaned up as part of it.

- `planner`: added "Reuse Before You Write" step 6. Whenever a plan adds or generalizes something, the summary asks the user (as a `:::question-text` block, showing the searches already run) where similar code might already live and which other components do or will share the feature. Places the user names go into the Reuse Inventory. Step 3 now also folds existing copies of the code the plan reuses, extends or edits. Added matching self-checks, and Phase 3 rules for the new `EXISTING DUPLICATE` suggestions: fixed in the same pass once every copy is confirmed to do the same job, the verifier re-checks moved callers, and a fold that changes behaviour goes to the user.
- `simplify`: its stated goal is now no new duplicate code and as little new code as possible. It has a new "Existing duplicates" angle and an `EXISTING DUPLICATE` kind for copies of code the change calls, extends or edits, listing every copy, how the copies differ and the callers to move.
- `planner` and `simplify` search by value as well as by name: the literal strings, numbers, keys, URLs, regexes, messages and config keys code uses, since copies often get renamed but keep the same values.
- `implementer` is unchanged: the search for existing code is done by the planner before the plan and by simplify after the code, so the implementer just follows the plan.
- README updated to match.

## 2026-12-24 17:53 EST — commit 6c04914ee0202b3aea10177538a75cc84c796f6d

**Goal:** see what each agent (planner, implementer, manual-verifier, simplify) costs in tokens, version by version, so a change to an agent file can be judged on whether it made the agent cheaper or more expensive.

- Added `tools/agent-usage/`, a read-only Python script over the Claude Code transcripts already on this machine. It sums each subagent run's tokens (counting each API response once), works out which version of the agent file the run used, and reports medians and p90s per agent and version. It also has `runs`, `versions` and `diff` commands.
- Versions are content hashes. Old project and user copies are rebuilt from git history, Claude Code file-history backups and recorded Write/Edit/Read results. Plugin runs are matched to the published commit installed when their session started. Every run is labelled `exact`, `inferred` or `uncertain` rather than guessed silently.
- Costs are API-equivalent only (`pricing.json`, list prices as of 2026-12-24). Your plan isn't billed per token.
- Out of scope for now: benchmark runs on a sample app, and a SubagentStart hook that would record the exact version at launch.
- Added a README section "Measuring token spend" and unit tests (`python3 -m unittest discover -s tools/agent-usage/tests`).
