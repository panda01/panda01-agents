# panda01-agents

Shared [Claude Code](https://code.claude.com/docs) subagents for planning, building and checking a change. They work as a set, in any repository and any language.

## Agents

| Agent | Model | What it does |
| --- | --- | --- |
| [`planner`](agents/planner.md) | Opus | Finds existing code to reuse, writes the change plan with diagrams and wireframes, and gets explicit approval before any code is written. |
| [`implementer`](agents/implementer.md) | Sonnet | Builds one unit of an approved plan, either source code or tests, and lints the files it touched. Reports anything that doesn't match the plan instead of working around it. |
| [`manual-verifier`](agents/manual-verifier.md) | Sonnet | Reproduces a bug before a fix, or checks a finished change and the features next to it, by using the real thing: a browser, API, CLI, job or migration. Never fixes code or writes tests. |

## How they work together

```mermaid
flowchart LR
  bug["Bug report"] --> repro["manual-verifier: reproduce"]
  repro --> plan["planner: write plan"]
  feature["Feature or refactor"] --> plan
  plan --> approve{"User approves?"}
  approve -- "No, revise" --> plan
  approve -- "Yes" --> code["implementer: source code"]
  code --> verify["manual-verifier: check"]
  code --> review["Code review"]
  verify --> clean{"Both clean?"}
  review --> clean
  clean -- "No, fix together" --> code
  clean -- "Yes" --> tests["implementer: tests, if planned"]
  tests --> checks["Full checks: tests, types, lint"]
```

The main Claude Code session starts each agent and passes work between them, with at most 2 agents running at once. The code review uses Claude Code's built-in `code-review` skill. It runs alongside the verifier, or right after it when running both would go over that limit.

## Install

Copy the agents into a project, from that project's root:

```sh
mkdir -p .claude/agents
cp /path/to/panda01-agents/agents/*.md .claude/agents/
```

This overwrites any agents there with the same names. To use them in every project on a machine, copy them to `~/.claude/agents/` instead. A project's own agent takes priority over a global one with the same name.

Start a new Claude Code session, then run `/agents` to check that they loaded.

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

- No code is written until the plan is approved.
- At most 2 agents run at once.
- The implementer never runs git commands that change anything, so its work is left uncommitted for you to review.
- Plans reuse or extend existing code before adding new code, and show what was searched.
- Tests are written only after the change has passed both the manual check and the code review.
- Temporary files and plans go in the project's scratch folder, or `claude_tmp/` if it doesn't name one. Add that folder to `.gitignore`.
- Plans are reviewed in [Plannotator](https://github.com/backnotprop/plannotator) when it's installed, and in chat otherwise.

## Making changes

Edit the agents here, then copy them to the projects that use them. Copies don't update themselves.

Keep anything about a single project out of these files. It belongs in that project's `CLAUDE.md`.
