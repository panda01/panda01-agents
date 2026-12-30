# panda01-agents

Shared [Claude Code](https://code.claude.com/docs) subagents for planning, building and checking a change. They work as a set, in any repository and any language.

## Agents

| Agent | Model | What it does |
| --- | --- | --- |
| [`planner`](agents/planner.md) | Opus | Does all the research first, finds existing code to reuse, writes a short summary for you and a full plan for the other agents, with diagrams and wireframes, and gets explicit approval before any code is written. |
| [`implementer`](agents/implementer.md) | Sonnet | Builds one unit of an approved plan, either source code or tests, and lints the files it touched. Reports anything that doesn't match the plan instead of working around it. |
| [`manual-verifier`](agents/manual-verifier.md) | Sonnet | Reproduces a bug before a fix, or checks a finished change and the features next to it, by using the real thing: a browser, API, CLI, job or migration. Never fixes code or writes tests. |
| [`simplify`](agents/simplify.md) | Same as your session | Suggests cleanups for changed code, aiming for no new duplicate code: duplicated or reusable code, duplicates that already exist in code the change builds on, needless complexity, wasted work and fixes made in the wrong place. The same checks as the `/simplify` command, but it never edits. |

## How they work together

```mermaid
flowchart LR
  bug["Bug report"] --> repro["manual-verifier: reproduce"]
  repro --> known{"Already know what to do?"}
  feature["Feature or refactor"] --> known
  known -- "No" --> plan["planner: write plan"]
  known -- "Yes, skip the plan" --> code
  plan --> approve{"User approves?"}
  approve -- "No, revise" --> plan
  approve -- "Yes" --> code["implementer: source code"]
  code --> verify["manual-verifier: check"]
  code --> review["Code review"]
  code --> simplify["simplify: suggest cleanups"]
  verify --> merge["Merge into one fix list"]
  review --> merge
  simplify --> merge
  merge --> clean{"All clean?"}
  clean -- "No, fix together" --> code
  clean -- "Fix changes the plan" --> newplan["new planner: add fix units"]
  newplan --> code
  clean -- "Yes" --> tests["implementer: tests, if planned"]
  tests --> testreview["simplify: light check of the new tests"]
  testreview --> checks["Checks on the changed files: tests, types, lint"]
```

The main Claude Code session starts each agent and passes work between them, with at most 2 agents running at once. The code review uses Claude Code's built-in `code-review` skill. It doesn't flag missing or out-of-date tests (those come later). It runs alongside the verifier, or right after it when running both would go over that limit. The `simplify` agent runs as soon as there's room. The review and `simplify` stay separate so each pass keeps its focus, but once they and the verifier are done the main session merges their reports into one fix list: findings with the same cause become one entry, a bug fix and a cleanup on the same code become one change, and the entries are grouped by the unit that owns them. Duplicates `simplify` finds (new ones and old ones in code the change builds on) and cleanups inside code the change edits are fixed along with any bugs; optional suggestions are listed for you to decide on.

## Add to a project

This repository is a Claude Code plugin (`panda01-agents`) and the marketplace that serves it (`panda01`).

**1. Declare it, once per project.** Add this to the project's `.claude/settings.json`, keeping anything already there, and commit it:

```json
{
  "extraKnownMarketplaces": {
    "panda01": {
      "source": { "source": "github", "repo": "panda01/panda01-agents" },
      "autoUpdate": true
    }
  },
  "enabledPlugins": {
    "panda01-agents@panda01": true
  }
}
```

**2. Install it, once per project on each machine.** From the project's root:

```sh
claude plugin marketplace add panda01/panda01-agents
claude plugin install panda01-agents@panda01 --scope project
```

**3. Remove old copies.** Delete `planner.md`, `implementer.md` and `manual-verifier.md` (and `simplify.md`, if there is one) from the project's `.claude/agents/`, and from `~/.claude/agents/` if they're there. Otherwise both versions load, and Claude may pick the old one. First move any project-specific rules in them to the project's `CLAUDE.md`.

**4. Keep the agents' notes.** Plugin agents store what they learn under a longer folder name. If the project has notes from old copies, rename the folders:

```sh
mv .claude/agent-memory/planner .claude/agent-memory/panda01-agents-planner
mv .claude/agent-memory/manual-verifier .claude/agent-memory/panda01-agents-manual-verifier
```

Start a new session and run `/agents` to check. The agents appear with the plugin's name in front, such as `panda01-agents:planner`.

## Set up a project

The agents don't assume a language, framework or toolset. They look for the project's setup in `CLAUDE.md` or `AGENTS.md`, then the README, the package or build files, and CI. If a project has no linter, for example, they say so and skip that step.

They work best when the project's `CLAUDE.md` covers what the code can't tell them:

```markdown
## Commands
- Dev server: <command and port>
- Tests: <all tests, and a single file>
- Type check / lint: <commands>

## Testing by hand
- Sign in: <how to create and use a throwaway test user>
- Database: <which one is safe to change, and whether any hold real data>

## Conventions
- <code style, doc comments, UI library, how schema changes are applied>
- Temporary files: <folder>
```

Without these, the agents play it safe: they treat the development database as if it holds real data, and never sign in as a real user.

### Built-in working rules

These apply in every project:

- No code is written until the plan is approved. When the main session already knows what to do (you said what to change), it skips the planner and briefs an implementer directly; every later check still runs.
- At most 2 agents run at once.
- The implementer never runs git commands that change anything, so its work is left uncommitted for you to review.
- Every plan is two linked files: a short summary you review, and the full plan the agents build from. Approving the summary approves both.
- Each implementer reads only its own unit's section of the full plan, plus the shared contracts and anything its unit names, by line range. Nothing is copied, so nothing drifts.
- Agents get only what is meant for them. Your messages and the questions and answers in chat are not passed to an agent unless one is directed at it and specific to its job.
- Plans come with the research already done and its sources listed. The only open questions are ones you have to decide.
- The planner asks each question in chat (AskUserQuestion) as soon as it comes up, during research or while writing the plan, instead of saving questions for the end. It pauses, gets the answer, and carries on, so the finished plan has no open questions.
- Once a plan is approved and any Approve notes are recorded, its planner is done. Any later change to the plan (a mismatch, a fix round, a follow-up) is made by a new planner. The planner, implementer and manual-verifier stop when their context gets summarized and hand back what is left, so a new one picks up.
- For tasks that involve code, the planner, implementer and manual-verifier use a language server (the `LSP` tool) for definitions, references and callers. If none is installed for the project's language, the planner asks you to install one (for example `/plugin install typescript-lsp@claude-plugins-official`) before planning, or to go ahead with text search only.
- The goal is no new duplicate code. Plans reuse or extend existing code before adding new code, search by name and by value (the same strings, numbers, keys and paths), and show what was searched. Duplicates that already exist in code the change builds on are folded into one.
- Tests are written only after the change has passed both the manual check and the code review.
- Tests don't check the same behavior twice. Plans search the existing tests before adding one, extend an existing test when it almost covers the case, test shared code once in its own tests instead of through every caller, and don't assert the same thing in both unit and end-to-end tests. When duplicated code is folded into one piece, its duplicated tests are merged too.
- New and changed test code gets a light `simplify` check for reuse and duplication, including test cases that repeat another test, limited to the lines the change made. There is no code review of the tests; running them is the check.
- Less is better: code comments are one short line, and every text a user sees (plans, reports, UI copy, messages) is as short as it can be.
- Every check (review, `simplify`, tests, types, lint) runs only on the edits the change is making and the code next to them, never on the whole repo. The review and `simplify` skip test files the change did not modify.
- Code the change edits is left cleaner than it was: `simplify` flags existing mess in the functions it edits, and that is fixed with the change.
- When the manual check fails, the verifier traces the failure with the language server and reports where in the code to start, with the call path, alongside the evidence.
- Temporary files and plans go in the project's scratch folder, or `claude_tmp/` if it doesn't name one. Add that folder to `.gitignore`.
- Plans are reviewed in [Plannotator](https://github.com/backnotprop/plannotator) when it's installed, with the summary first. Otherwise the summary is shown in chat with the path to the full plan.

## Making changes

1. Edit the agents here.
2. Bump `version` in `.claude-plugin/plugin.json` ([semver](https://semver.org): patch for wording fixes, minor for new behavior, major for changes that break how projects use the agents). Set it only there, not in `marketplace.json`.
3. Run `claude plugin validate --strict .` to check the files.
4. To try the change before pushing, run `claude --plugin-dir /path/to/panda01-agents` in any project.
5. Commit and push.

Installed copies update only when the version changes: a pushed commit that keeps the same version never reaches anyone. Projects pick up a new version in the background, within about 10 minutes of the first message in a session, and use it from the next session. To update right away:

```sh
claude plugin marketplace update panda01
claude plugin update panda01-agents@panda01 --scope project
```

Keep anything about a single project out of these files. It belongs in that project's `CLAUDE.md`.

### CI

GitHub Actions (`.github/workflows/ci.yml`) runs on every push to any branch:

| Job | What it checks |
| --- | --- |
| Plugin validation | `claude plugin validate --strict .` with the latest Claude Code. Warnings fail too. |
| Version bump | `tools/ci/check_version.py`: `plugin.json` has a semver version, `marketplace.json` sets none, the version never goes down, and it went up if any plugin file changed. On `master` the push is compared with the commit before it; on other branches, with where the branch forked from `master`, so a branch needs one bump in total. Files Claude Code never loads from the plugin don't need a bump: `tools/`, `.github/`, `.claude/`, `README.md`, `AI_JOURNAL.md`, `.gitignore` and `LICENSE`. |
| Python tests | The `tools/agent-usage` and `tools/ci` tests on the latest Python. |
| Markdown links | [lychee](https://github.com/lycheeverse/lychee), offline: links to files in the repo and `#anchors` must exist. `https://` links aren't fetched. |

To run them locally: `claude plugin validate --strict .`, `python3 tools/ci/check_version.py --branch <branch> --default-branch master`, the two test commands below, and `docker run --rm -v "$PWD":/repo:ro -w /repo lycheeverse/lychee --offline --include-fragments --no-progress './**/*.md'`.

This repository's own instructions for Claude are in `.claude/CLAUDE.md`. A `CLAUDE.md` at the root would be the plugin root, where Claude Code doesn't load it and the validator warns.

## Measuring token spend

`tools/agent-usage/agent_usage.py` reports how many tokens each agent uses, split by the version of its definition file. It reads the Claude Code transcripts on your machine (`~/.claude/projects`) and changes nothing there. It needs only Python 3, with no packages.

```sh
python3 tools/agent-usage/agent_usage.py report                    # every agent and version
python3 tools/agent-usage/agent_usage.py report --agent planner --since 2026-12-01 --project forge
python3 tools/agent-usage/agent_usage.py report --json             # or --csv
python3 tools/agent-usage/agent_usage.py runs --agent simplify     # one line per run
python3 tools/agent-usage/agent_usage.py plans                     # what a plan costs end to end, per planner version
python3 tools/agent-usage/agent_usage.py plans --list --since 2026-12-27   # one line per plan, or --json
python3 tools/agent-usage/agent_usage.py versions                  # each version, when it was first seen and where
python3 tools/agent-usage/agent_usage.py diff <version> <version>  # what changed between two versions (prefixes work)
```

A **version** is the first 12 hex digits of the sha256 of the file's text, so the same text gets the same id wherever it came from (a project copy, `~/.claude/agents` or the plugin). Token figures are medians and 90th percentiles per run, counting each API response once. `$` is the API-equivalent price from `tools/agent-usage/pricing.json` (list prices, dated). It's a yardstick only: a claude.ai plan isn't billed per token. Update that file when prices change.

**How a run is matched to a version.** No transcript records which agent text a run used, so the tool works it out:

- **Plugin runs** (`panda01-agents:<agent>`): plugins load when a session starts, from one cache folder per version. Before the plugin set a `version`, every commit was its own version, named by its first 12 hex digits. Since then a version is published by the commit that introduced it, unless an install record names the exact commit. Commits that kept a version string count only as doubt, since a fresh install could have picked one up. The run gets the newest published version that had reached this machine (its cache folder, install record or, failing those, commit time) when its session began, and that defines the agent.
- **Project and user copies** (before the plugin): Claude Code uses the closest `.claude/agents/<agent>.md` between the working directory and the repository root, then `~/.claude/agents/<agent>.md`, and rereads a file when it changes. Each file's history is rebuilt from git commits (read-only), Claude Code's file backups in `~/.claude/file-history`, and the Write, Edit and full Read results in transcripts. The run gets the content the file had when it started.

Each run also gets a **confidence**:

| Confidence | Meaning |
| --- | --- |
| `exact` | The evidence pins down the content the run used. |
| `inferred` | A best guess from timing: a plugin update that a long-running session may not have loaded, or a deleted worktree read from its branch in the main checkout. |
| `uncertain` | The file changed with no record of when (an edit outside Claude, or a commit of work edited earlier), or no definition file could be found. The run is credited to the content seen before the change; the note names the other candidate. |

`report` shows the mix as e/i/u, and `runs --json` gives the reason for each run.

**How runs are linked to a plan.** `plans` groups each plan with the planner runs that wrote it and the implementer, simplify and manual-verifier runs that carried it out, and sums what they spent. A plan is its files under `<scratch>/plans/`: the summary and the full plan (`-details.md`, or the older `-detailed.md` and `-summary.md`) share one key, within one project.

- **A planner run** belongs to the plan it produced: the last `PLAN FILE:` it handed back, else the last plan file it wrote with Write or Edit, else the last plan file one of its Bash commands named. A revision planner edits the plan it revises, so it joins that plan, even from another session. A plan is credited to the version of the first planner that wrote it.
- **Other runs** are `exact` when their brief (first prompt) names one plan that a planner wrote. They are `inferred` when the brief names several such plans, or none: then the latest plan of the same project begun before the run is taken, from the named plans or else from the run's session. A run with no such plan is left out and counted below the table, as are planner runs that wrote no plan file (stopped, or paused for questions and never resumed).

`--since` and `--project` pick plans by when and where they began; every run is used for linking, so a plan keeps the runs that came after the cut-off.

Limits: a session that ran the plugin from a local folder (`claude --plugin-dir`) is credited to the installed commit, not to the uncommitted files. Agent files in subfolders of `.claude/agents` are matched by file name only. Rebuilt versions and a scan index are cached in `~/.cache/panda01-agents/`, so later runs take a few seconds. Delete that folder to rebuild from scratch.

Tests: `python3 -m unittest discover -s tools/agent-usage/tests`, and for the CI scripts `python3 -m unittest discover -s tools/ci/tests`.
