# AI journal

## 2026-12-30 09:21 EST — commit 4476754

**Goal:** one fix list per Phase 3 round, without merging the reviewers. The `code-review` skill (bugs) and the `simplify` agent (quality) stay separate, focused passes. The orchestrator now merges their reports and the verifier's into one deduplicated list, so overlapping findings are fixed once and in a consistent way.

- `planner` Phase 3: a new "One fix list" step, run before any fix. It has five parts: collect what to fix and what goes to the user; merge items that share a file:line or a cause, naming every source; settle overlaps (a bug fix and a cleanup on the same code become one change, or the bug fix wins and the cleanup goes to the user; a bug that other copies of an existing duplicate share goes to the user); group entries by owning unit, sending plan-changing entries to a new planner; and show the user the list once. "Fixing" now briefs each unit's implementer with its entries, and later rounds don't raise settled items again unless their code changed.
- `planner` description: the step list mentions the merge.
- README: the diagram has a merge node, and the prose explains why the reviewers stay separate and what the merge does.
- `plugin.json`: 1.4.0 → 1.5.0.

## 2026-12-28 12:43 EST — commit d9a84dc

**Goal:** when the orchestrator already knows what to do (the user said what to change), it skips the planner: no plan is written or reviewed. Only planning is skipped; every later step still runs.

- `planner` description: use it only when the orchestrator does not already know what to do. When it does, the change goes to an implementer with a direct brief. The description lists the later steps, since their rules otherwise reach the orchestrator only through a plan: Mode A for a bug; then the verifier, the code review (no `--fix`, changed lines only, no untouched tests) and `simplify` on one revision; fixes through new implementers; tests only if asked; then the checks on the changed files. Dropped "always, however small" and the line that forced a plan for agent, config and repo changes.
- `implementer`: accepts a direct brief (the request word for word, the files it may edit, the exact change in each, the language server). The brief is its plan for every rule, mismatches included. It reports BLOCKED if the brief leaves out the files or the change.
- `manual-verifier`: with no plan, the brief gives the request and what to check, in place of the plan's test steps.
- README: the diagram shows the skip path for bugs and features, and the working rules say when the planner is skipped.
- `plugin.json`: 1.3.0 → 1.4.0.

## 2026-12-27 14:20 EST — commit e801701

**Goal:** see what a plan costs end to end, so each planner version can be judged by the planner's own spend plus the implementer, simplify and manual-verifier runs that carried out its plans, not by its own spend alone.

- New `plans` command in `tools/agent-usage/agent_usage.py`: per planner version, the number of plans, median and p90 cost per plan, and the median runs and cost of each downstream agent per plan. `--list` gives one line per plan, and `--json` gives every run with its link and the reason for it. `--since` and `--project` filter plans, not runs, so linking still sees every run.
- New `tools/agent-usage/plans.py`: a plan is its plan files' key within a project. Planner runs join the plan they produced, so revision planners count too, even from another session. Other runs link `exact` by the plan file named in their brief. They link `inferred` (the latest plan begun before them, in the same project) when the brief names several plans or none. Runs with no plan, and planner runs that wrote no plan file, are counted separately.
- `runs.py`: each run records the plan keys in its brief and the plan it produced: its `PLAN FILE:` hand-off, else its Write or Edit of a plan file, else a plan path in its Bash commands, because planners also edit plans with `mv`, `sed` and scripts. The summary, `-details`, `-detailed` and `-summary` files share one key.
- Tests for plan keys, the brief, the priority of what a planner produced, exact, cross-session and inferred links, the project boundary, and revision planners. README documents the command and the linking rules.
- On current data, 490 downstream runs link exactly and 316 are inferred. The 108 unlinked runs are mostly Phase 0 verifier runs that start before any plan.

## 2026-12-27 13:02 EST — commit 5fb5d00

**Goal:** agents get only what is directed at them and specific to their job. The user's messages and the chat's questions and answers are no longer passed to them as background.

- `planner`, `implementer`, `manual-verifier` descriptions: the orchestrator sends nothing beyond the brief and job-specific follow-ups. A user message or Q&A goes in only when it is directed at that agent and specific to its plan, unit or checks, and then only that part. The verifier's "user decisions since" is limited to those that apply to its checks.
- The same three agents' "Fresh context": replaced "may be copied to you as background" with "You get only your brief and coordinator messages about your own job. Ignore anything else that reaches you." It no longer lists what is not sent, since that list wrongly covered answers and decisions the agents are meant to get (simplify review).
- README: one working-rules line on the above.

## 2026-12-27 13:10 EST — commit 5fb5d00

**Goal:** apply the whole-file simplify review of the agent files, so the "new planner after approval" rule covers every phase, agrees with the implementer's rules, and is stated once.

- `planner` Phase 1: the one fix-routing sentence now holds the trigger for every phase (3, 4 and 5): a fix that adds a file, function, type, component or unit, touches more than one unit's files, or changes what the approved plan decided goes first to a new planner. A mismatch needs a new planner only when its resolution changes the plan. Phase 3 *Fixing* points to Phase 1.
- `planner` step 7: revise only the affected units (no "as in step 6" full rewrite), return unit ids instead of line ranges (the orchestrator greps them), and drop repeated rules. The self-check allows step 6 and step 7 replies. The description covers an Approve with no notes and passes a summarized planner's report to the new one. The summarized-planner report says what it holds. Fixed the comma splice in the code-review sentence.
- `implementer`: a mismatch goes to "a new planner, if the plan must change". A new implementer after CONTEXT SUMMARIZED gets the old one's LEFT UNDONE.
- README: the diagram shows the new-planner path for fixes, and line 36 no longer repeats the skip-test-files rule.

## 2026-12-27 12:58 EST — commit 5fb5d00

**Goal:** apply the simplify review of the "new planner after approval" change, so its rules don't contradict the Approve-notes step or the verifier's cleanup, and say how a new planner extends an approved plan.

- `planner` description: a planner is done once it has recorded any Approve notes (the earlier wording forbade sending them). Dropped the sentence that repeated the answer and annotation routing.
- `planner` Phase 3: the *Fixing* bullet is now just the trigger for a new planner, with no repeat of the brief or the implementer routing. The code-review paragraph states the test-file rule and its reason once, and says a dropped test finding is not a finding about the change.
- `planner` Plannotator step 7: a new planner given approved plan files revises them in place, adds `brief:` markers and Section 3a waves for new units, and returns review only when approved behaviour changes. Otherwise it returns the new line ranges.
- "Fresh context" in all three agents: stop and send the usual report marked CONTEXT SUMMARIZED, with what is left undone marked. The verifier cleans up and fills in "For the next verifier". The planner says what state its plan files are in.
- README: names the three agents that stop on summary, and drops the repeated "before tests" clause.

## 2026-12-27 12:45 EST — commit 5fb5d00

**Goal:** after approval, no planner gets reused and grows its context. Once a plan is approved, every later plan change goes to a new planner. Any agent whose context gets summarized stops and hands back instead of working on from a lossy summary. In the login-app run, the coordinator kept messaging the original planner with findings and a whole fix round until its context ran out, and it carried on from the summary anyway.

- `planner` description: answers, annotations and Approve notes go to the same planner only until approval. After that, mismatches, fix rounds, follow-ups and new requests each get a new planner, briefed with the new input word for word.
- `planner` Phase 1: a new planner revises the plan for a mismatch.
- `planner` Phase 3 *Fixing*: fixes that add a file, function, type, component or unit, touch more than one unit's files, or need a user decision go to a new planner, which adds fix units to the same plan files. Other fixes go straight to new implementers.
- `planner`, `implementer`, `manual-verifier` "Fresh context": when summarized, stop and report what is done, what is left and the state of the changed files.
- README: one working-rules line on the above.

## 2026-12-27 11:07 EST — commit 5fb5d00

**Goal:** the Phase 3 code review runs before any tests are written, so it must not read or report on test files the change hasn't touched, including findings about missing tests, missing coverage, or existing tests the change will break.

- `planner`: the Phase 3 code-review brief now says this in plain words and why (Phase 4 plans the test updates, the Phase 5 test run catches the rest). Any such finding the review still returns is dropped, not fixed or listed.
- README: the code-review sentence says it skips untouched tests and doesn't flag missing or out-of-date ones.

## 2026-12-26 23:10 EST — commit 5044f5c

**Goal:** apply a simplify review of the whole files read together (not just the diff), so the agents stop contradicting each other and each rule lives in one place. Phase 0 reproduction now runs before planning.

- `planner`: Phase 0 runs before the planner. The orchestrator starts the manual-verifier in Mode A and briefs the planner with its report; the plan cites it. With no report for a bug, the planner returns a blocker. Description and self-check updated to match.
- `planner` contradictions fixed: "Approved with Notes" notes are recorded in both files, not "carried as guidance". The prelude always goes to an implementer (dropped "or inline"). The dispatch and lint rule is stated once, in Phase 1 (dropped the stale "Sonnet at medium effort"). The Section 3 example now has its missing `Reuse checked:` and Doc comments lines.
- `planner` duplicates folded: fix routing stated once in Phase 1, with Phases 3, 4 and 5 pointing to it. The Phase 4 start condition and test-unit rules are no longer restated. Verifier re-check rules point to the manual-verifier's description. The three simplify-label bullets became one. Removed the Phase 5 scope repeat, the third copy of the e2e question rule, the "Your Workflow" list, the multi-surface and visible-behavior request rules (fixture search moved into the Phase 2 handoff), and "When to Escalate" (its kinds merged into the question list). "Other callers" now says to list them under Check with LSP when the LSP found them.
- `implementer`: the test-unit start condition says "Phase 4, once Phases 2 and 3 are clean" (it had left out simplify). The follow-up bullet no longer re-lists rules.
- README: cleanups are fixed with the change; only the planner asks you to install a language server; the test-check paragraph folded into the working-rules list.

## 2026-12-26 22:37 EST — commit 5044f5c

**Goal:** apply the third simplify review: the implementer's description is the only place the briefing rule lives, and the plan states test units and wireframe references once.

- `implementer`: the follow-up rule now says a resolved mismatch after a revision carries the sections' new line ranges; dropped the repeated "freshly found line ranges".
- `planner`: Phase 1 points to the implementer's description for follow-ups. Phase 4's test option points to Section 3's test units instead of listing files and assertions again. The wireframe rule says units list it as `wireframe-<screen>`. A blank line fixes the Section 3 list rendering as one flat list.

## 2026-12-26 22:34 EST — commit 5044f5c

**Goal:** apply the second simplify review so the brief-marker design is stated once and its examples match its rules, so the orchestrator always greps for the right marker.

- `implementer`: unit markers written as `brief:unit-a`, `brief:unit-prelude`, … instead of `brief:unit-<id>`, which read as `brief:unit-unit-a`.
- `planner`: **Also read** lists brief ids, not headings. The wireframe rule points to Section 3's marker rule instead of restating it (only wireframes a unit lists are wrapped). The shared-contracts example adds `--subtitle-bg` and drops the builder/user notes that Depends on/Exposes already give. The 3a example no longer repeats Unit A's stub permission. Removed the redundant bold-labels bullet and Phase 1's "found fresh at each dispatch".

## 2026-12-26 22:31 EST — commit 5044f5c

**Goal:** apply the simplify review of the "implementer reads only its sections" change. Each rule is stated once, and section ranges are found reliably even when the plan contains `##` lines inside code fences.

- `planner`: each briefable section (shared, each unit, each wireframe a unit names) sits between `<!-- brief:<id> -->` and `<!-- /brief:<id> -->` lines, found with `grep -nE '<!-- /?brief:'`, replacing `grep -n '^##'`. The test-unit details moved from 3a into Section 3's unit list. The Section 3 example now shows the same subtitle split as 3a, with real shared contracts, bold labels and markers. Phase 1 and the three fix-brief lines point to the implementer's description instead of repeating the briefing rule. Two redundant "Section 3 vs 3a" notes removed.
- `implementer`: the description holds the only full briefing rule (markers, fresh ranges per brief). Reads and checks ranges by marker. Code units are no longer called "a unit from Section 3a".

## 2026-12-26 22:27 EST — commit 5044f5c

**Goal:** an implementer gets only the part of the plan its unit needs, not the whole plan. It reads its own sections of the full plan by line range instead of a copy, so there is less context and nothing can drift.

- `planner`: Section 3 is now grouped by unit: `### Shared contracts and decisions` (language server, contracts more than one unit uses, shared decisions), then one self-contained `### Unit <id> — <name>` section per unit (kind, part, files, owns, depends on, exposes, decisions, LSP symbols, **Also read**, checklist, test assertions). 3a keeps only the split, waves, why it is safe and the flowchart. Wireframes get `#### Wireframe: <screen>` headings so units can name them.
- Phase 1 and every fix brief (Phases 3, 4 and 5) name the plan file, the unit and its line ranges, found fresh with `grep -n '^##'` at each dispatch. A resolved mismatch after a revision sends the new ranges.
- `implementer`: reads only the given ranges, never the rest of the plan. Anything missing from them is a mismatch. Description tells the orchestrator how to brief it.
- README rule added. `plugin.json` 1.2.0 → 1.3.0 (new behavior).

## 2026-12-26 17:56 EST — commit 6bd714d

**Goal:** the review and `simplify` look only at the change and the code next to it, skipping tests the change did not modify, and code the change touches ends up cleaner than it was. When the verifier finds a failure, it uses the language server to say where in the code to start looking, and sends that back with the findings.

- `simplify`: "Stay on the change" now means the changed lines and the code next to them (callers, callees, the rest of each edited function). Two new rules: leave touched code cleaner, and skip unmodified test files outside test-review mode. New "Touched code" angle and `CLEANUP` label for existing mess inside edited code.
- `manual-verifier`: for each FAIL or REGRESSION it traces the failing entry point with go to definition and call hierarchy, then reports the file:line to start at (confirmed or likely, LSP or grep) and the call path. Issues Found has a set format for this.
- `planner` Phase 3: the code review is told the same scope (changed and adjacent code, no unmodified tests). `CLEANUP` suggestions are fixed in the same pass unless they change behavior. Fix briefs carry the verifier's file:line and call path.
- README rules updated. `plugin.json` 1.1.0 → 1.2.0.

## 2026-12-26 01:14 EST — commit 1a0ba1e

**Goal:** less is always better. Code comments are one short line where possible, and all text a user sees (plans, questions, reports, UI copy, messages, CLI output) is as short as it can be.

- `planner`: rule 10 (short user-facing text; plan comments, UI copy and messages short), one-line doc comments in Section 3 and its example, short wireframe copy, new self-check.
- `implementer`: one-line comments, short user-facing text, short report lines.
- `simplify`: Simplification flags comments and user-facing text longer than needed; short report lines.
- `manual-verifier`: one line per step, check or finding.
- README rule added. `plugin.json` 1.0.1 → 1.1.0 (new behavior).

## 2026-12-25 18:33 EST — commit 1a0ba1e

**Goal:** stop the planner from asking the user where similar code might live and which other components share the feature. The planner still searches for existing code (by name and by value), records it in the Reuse Inventory and builds on it, but it no longer pauses to ask the user about places its search missed.

- `planner`: removed "Reuse Before You Write" step 6 (the reuse question and its example) and every reference to it: the hard rule 7 wording, "Ask the user only what research cannot answer", the list of question kinds in "Ask Questions As They Come Up", the free-text question example, the Reuse Inventory's "places the user named" item, and the matching self-check.
- README rule updated to match.
- `.claude-plugin/plugin.json`: version 1.0.0 → 1.0.1, since a plugin file changed (required by the CI version check).

## 2026-12-25 17:13 EST — commit 94beb5e

**Goal:** give this repository CI that catches a broken plugin before projects install it: strict plugin validation, a version bump on every plugin change, the Python tests and local Markdown links, on every push to any branch. Strict validation required a plugin version and moving the repo's CLAUDE.md out of the plugin root. Adding a version changes how installs update, so the CI also makes sure no plugin change ships without a bump, and the token-usage tool learned to read version-named installs.

- `.github/workflows/ci.yml`: four jobs. `claude plugin validate --strict .` with the latest Claude Code, the version-bump check, the `tools/agent-usage` and `tools/ci` tests on the latest Python, and lychee 0.24.2 offline (file links and `#anchors`, no `https://` fetches).
- `.claude-plugin/plugin.json`: `"version": "1.0.0"`, set only there as the docs advise (it overrides the marketplace entry). From now on installed copies update only when it changes.
- `tools/ci/check_version.py` (new, with tests): semver version present, none in `marketplace.json`, never lower, and higher whenever a plugin file changed. Dev-only paths (`tools/`, `.github/`, `.claude/`, `README.md`, `AI_JOURNAL.md`, `.gitignore`, `LICENSE`) need no bump. On `master` it compares with the commit before the push. On other branches it compares with the fork point from `master`, so a branch needs one bump in total.
- `CLAUDE.md` moved to `.claude/CLAUDE.md`. Claude Code still loads it for this repo, and the validator no longer warns that a plugin-root CLAUDE.md is never loaded.
- `tools/agent-usage/versions.py`: `PluginHistory` now computes each commit's version the way Claude Code does (`plugin.json`, then the marketplace entry, then the 12-digit commit prefix) and finds cache folders and install records by that version. A pinned version is published by the commit that introduced it, or the commit an install record names (`gitCommitSha`). Later commits that kept the string count only as doubt. Versionless history is unchanged: all 643 runs on this machine were attributed exactly as before. 4 new tests.
- README: release steps (bump the version, strict validate), a CI section, and the plugin-run matching rule updated.

## 2026-12-25 15:59 EST — commit 94beb5e

**Goal:** have the planner ask each question the moment it comes up, during research or while writing the plan, instead of holding questions until all research is done (`QUESTIONS BEFORE PLAN`) or until the plan is finished (Plannotator question blocks in the summary). The user decides while the question is fresh, and the planner never builds research or plan text on a guess the answer would undo.

- `planner`: "Questions Before the Plan" replaced by "Ask Questions As They Come Up". As soon as a question has come up and the research that question itself needs is done, the planner pauses and returns a `QUESTIONS FOR USER` report (same format as before, plus a line saying where it paused). Questions already ready at that moment go together, but it never waits to collect more. After the answers it carries on from where it paused, rewriting any plan text an answer changes, and may pause again. Covers scope, intent, approaches, shortcuts, the reuse question, the Phase 4 test question, fixtures, research blockers and the language-server install request.
- `planner`: the summary no longer has a Questions section or Plannotator `:::question` blocks, and neither plan file carries open questions. The shortcuts line at the top of the summary stays in bold, now listing the shortcuts the user chose to keep after being asked. The reuse question example, the Phase 4 statement, Section 1, the Plannotator steps, the workflow and the self-checks were updated to match.
- `planner` description: tells the main thread to ask each `QUESTIONS FOR USER` report right away and send answers back to the same planner, which may pause several times per plan.
- README rule updated to match.

## 2026-12-25 10:45 EST — commit 204f29e

**Goal:** have the planner ask the questions it already knows before it writes the plan, instead of holding them for the plan summary, so the plan is written once with the answers settled. Also have the planner use a language server (LSP) for code tasks, and ask the user to install one when none is available.

- `planner`: new "Questions Before the Plan" section. After research and before writing any plan file, the planner returns a `QUESTIONS BEFORE PLAN` report in a set format (header, question, multi-select, 2–4 options with the recommendation first). The main thread asks them with AskUserQuestion and sends the answers back to the same planner through SendMessage. Only questions that come up while writing the plan go in the summary as Plannotator blocks. The reuse question, the Phase 4 test question, the workflow step, the Plannotator step 3 and the self-checks were updated to match.
- `planner` description: replaced "never ask plan questions in chat (prose or AskUserQuestion)" with the pre-plan question flow for the main thread.
- `planner`: new "Code intelligence (LSP)" section and `LSP` added to its tools. For code tasks it checks for a working language server and uses it for definitions, references, callers, types, symbols and diagnostics, with grep still covering literal values and what the server cannot see. With no server, it asks before the plan whether to install the matching `*-lsp` plugin from `claude-plugins-official` (then restart and start a new planner) or plan with grep only. It never installs anything itself. Skipped for tasks with no code.
- README rules updated to match.
- `implementer` and `manual-verifier`: `LSP` added to their tools, with a "Code intelligence (LSP)" section each. The implementer checks the real signatures of what the plan names (a difference is a mismatch), finds callers before changing a signature or export (callers outside its unit are reported, not edited), and reads diagnostics on its own files. The verifier uses references and call hierarchy to map the blast radius for regression checks, follows the failing path in Mode A, and reports new diagnostics as supporting evidence only. With no language server, both carry on with grep and say so in their report. Neither asks the user to install one, because the planner already asked before the plan.
- Telling them to use it: the planner names the language server (or "none: grep only") in Section 3a and in the Phase 2 handoff, and lists the symbols each unit and the verifier should check with it. The implementer and verifier descriptions tell the main thread to pass that along in every brief.

## 2026-12-25 00:46 EST — commit 68632590ed5e89efd269667861ef8b71c9eb0005

**Goal:** apply the no-duplicates rule to tests too: tests should not check the same behavior twice, as far as possible. Plans already avoided duplicate source code, but nothing stopped a new test from repeating an existing test, testing shared logic again through every caller, or asserting the same thing in a unit test and an end-to-end test.

- `planner`: new "Test each behavior once" rules in Phase 4: search the existing tests (by name and by value) before planning a test, extend an existing test that almost covers the case, test shared code once in its own tests and have callers' tests cover only what each caller adds, one level (unit or end-to-end) per behavior, merge the duplicated tests of code being folded into one piece (listing each removed test and what now covers it; unclear cases go to the user), and share setup between new tests.
- `planner`: each planned assertion in Section 3a carries a `Coverage checked:` line; the Phase 4 plan statement and the self-checks were updated to match. The light test review now handles `REDUNDANT TEST` suggestions: removed or merged once the orchestrator confirms the other test checks the same behavior with the same inputs, or sent to the user when removal would leave something unchecked.
- `planner`: fixed a run-on line in Phase 3 where the `OPTIONAL` bullet was joined to the `EXISTING DUPLICATE` bullet.
- `simplify`: test-review mode now looks for redundant tests (same behavior and inputs as an existing or another new test, shared logic re-tested through a caller, unit branches re-asserted end to end) and reports them with the new `REDUNDANT TEST` kind. Description and report format updated.
- README rules updated to match.

## 2026-12-24 23:52 EST — commit e46791df8a644b58483b5b8b8883d3f1ff8cacec

**Goal:** have the test code a change adds get a light check too, and make every check look only at the edits the change is making now, never the whole repo or earlier commits. Until now `simplify` ran only in Phase 3, before any tests existed, so test code never got reuse or duplication suggestions. Tests get `simplify` only, with no code review: running them is their check.

- `planner`: new rule "Every check runs on the edits this change is making". The review, `simplify`, the light test review and the Phase 5 chain look only at the uncommitted edits (`git status --porcelain` with untracked files, `git diff HEAD` for lines). Phase 3 now briefs `simplify` with that file list.
- `planner`: new "Light test review" step at the end of Phase 4, run only when tests were written. It sends `simplify` in test-review mode the test edits: new test files whole, and only the changed lines of existing ones. Suggestions outside those edits are neither fixed nor listed. `DUPLICATE` fixes go to a new test-unit implementer, and `OPTIONAL` ones are listed for the user. It runs once, and again only on lines where a fix added a new helper, fixture or test file. The Phase 4 plan requirements, the Phase 5 heading and the self-checks were updated to match.
- `simplify`: with no target in the brief, it now reviews only the uncommitted edits. It no longer adds the branch's committed diff unless the brief names it. New "Test-review mode": Reuse angle only (existing fixtures, factories, mocks, helpers and setup, and setup copied between the new tests), reports only on the listed test lines, never suggests dropping or weakening a test, and uses only `DUPLICATE` and `OPTIONAL`.
- README: diagram and rules updated to match.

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
