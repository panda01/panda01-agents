# AI journal

## 2026-12-24 17:53 EST — commit 6c04914ee0202b3aea10177538a75cc84c796f6d

**Goal:** see what each agent (planner, implementer, manual-verifier, simplify) costs in tokens, version by version, so a change to an agent file can be judged on whether it made the agent cheaper or more expensive.

- Added `tools/agent-usage/`, a read-only Python script over the Claude Code transcripts already on this machine. It sums each subagent run's tokens (counting each API response once), works out which version of the agent file the run used, and reports medians and p90s per agent and version. It also has `runs`, `versions` and `diff` commands.
- Versions are content hashes. Old project and user copies are rebuilt from git history, Claude Code file-history backups and recorded Write/Edit/Read results. Plugin runs are matched to the published commit installed when their session started. Every run is labelled `exact`, `inferred` or `uncertain` rather than guessed silently.
- Costs are API-equivalent only (`pricing.json`, list prices as of 2026-12-24). Your plan isn't billed per token.
- Out of scope for now: benchmark runs on a sample app, and a SubagentStart hook that would record the exact version at launch.
- Added a README section "Measuring token spend" and unit tests (`python3 -m unittest discover -s tools/agent-usage/tests`).
