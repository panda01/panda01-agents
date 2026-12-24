#!/usr/bin/env python3
"""Token spend of the panda01 agents, split by the version of each agent file.

Reads Claude Code transcripts on this machine and never changes them.

    python3 tools/agent-usage/agent_usage.py report [--agent planner] [--since 2026-12-01]
    python3 tools/agent-usage/agent_usage.py runs --agent simplify
    python3 tools/agent-usage/agent_usage.py versions
    python3 tools/agent-usage/agent_usage.py diff <version> <version>

Each version is the first 12 hex digits of the sha256 of the agent file's
text.  Every run also carries a confidence:

    exact      the evidence shows which content the run used
    inferred   a best guess from timing (plugin updates, deleted worktrees)
    uncertain  the file changed without a record, or could not be found
"""

from __future__ import annotations

import argparse
import collections
import csv
import difflib
import json
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from runs import AGENTS, USAGE_FIELDS, Run, find_runs, session_start  # noqa: E402
from versions import ContentStore, History, PluginHistory, main_repo_for  # noqa: E402

CLAUDE_DIR = Path.home() / ".claude"
REPO = HERE.parent.parent  # this plugin's repository


# --------------------------------------------------------------------------- pricing


class Pricing:
    """API-equivalent USD, from pricing.json (a yardstick, not a bill)."""

    def __init__(self, path: Path = HERE / "pricing.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        self.source, self.retrieved = data.get("_source"), data.get("_retrieved")
        self.models: dict[str, dict] = data["models"]
        self.unpriced: collections.Counter[str] = collections.Counter()

    def rates(self, model: str) -> dict | None:
        best = None
        for prefix in self.models:
            if model.startswith(prefix) and (best is None or len(prefix) > len(best)):
                best = prefix
        return self.models[best] if best else None

    def cost(self, run: Run) -> float | None:
        total = 0.0
        for m in run.messages:
            rates = self.rates(m.model)
            if rates is None:
                self.unpriced[m.model] += 1
                return None
            u = m.usage
            prompt = u["input_tokens"] + u["cache_read_input_tokens"] + u["cache_creation_input_tokens"]
            long = rates.get("long_prompt")
            if long and prompt > long["over_tokens"]:
                rates = long
            total += (
                u["input_tokens"] * rates["input"]
                + u["cache_write_5m_tokens"] * rates["cache_write_5m"]
                + u["cache_write_1h_tokens"] * rates["cache_write_1h"]
                + u["cache_read_input_tokens"] * rates["cache_read"]
                + u["output_tokens"] * rates["output"]
            ) / 1_000_000
        return total


# --------------------------------------------------------------------------- collection


def collect(args) -> tuple[list[Run], History, PluginHistory]:
    store = ContentStore()
    projects = Path(args.claude_dir) / "projects"
    history = History(projects, Path(args.claude_dir) / "file-history", store,
                      user_agents=Path(args.claude_dir) / "agents")
    plugin = PluginHistory.load(Path(args.repo), store, plugins_dir=Path(args.claude_dir) / "plugins")
    runs = [r for r in find_runs(projects) if r.start is not None]
    for run in runs:
        if run.scope == "plugin":
            sha, commit, conf, note = plugin.attribute(run.agent, session_start(run), run.start)
            run.version, run.version_path = sha, f"plugin@{commit[:12]}" if commit else None
        else:
            sha, path, conf, note = history.attribute(run.agent, run.cwd, run.git_branch, run.start)
            run.version, run.version_path = sha, path
        run.confidence, run.attribution_note = conf, note
    return filter_runs(runs, args), history, plugin


_project_cache: dict[str, str] = {}


def project_of(cwd: str | None) -> str:
    """Name of the main repository a working directory belongs to."""
    if not cwd:
        return "unknown"
    if cwd not in _project_cache:
        repo = main_repo_for(Path(cwd))
        _project_cache[cwd] = (repo or Path(cwd)).name
    return _project_cache[cwd]


def filter_runs(runs: list[Run], args) -> list[Run]:
    out = runs
    if getattr(args, "agent", None):
        out = [r for r in out if r.agent == args.agent]
    if getattr(args, "since", None):
        since = datetime.fromisoformat(args.since)
        if since.tzinfo is None:
            since = since.replace(tzinfo=timezone.utc)
        out = [r for r in out if r.start >= since]
    if getattr(args, "project", None):
        out = [r for r in out if args.project.lower() in project_of(r.cwd).lower()]
    return sorted(out, key=lambda r: r.start)


# --------------------------------------------------------------------------- stats


def median(values):
    return statistics.median(values) if values else None


def p90(values):
    """Nearest-rank 90th percentile."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, -(-9 * len(ordered) // 10))  # ceil(0.9 n)
    return ordered[rank - 1]


def fmt_tokens(n) -> str:
    if n is None:
        return "-"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n / 1_000:.0f}k"
    return str(int(n))


def fmt_usd(v) -> str:
    return "-" if v is None else f"${v:,.2f}"


def summarise(runs: list[Run], pricing: Pricing) -> list[dict]:
    groups: dict[tuple[str, str], list[Run]] = collections.defaultdict(list)
    for r in runs:
        groups[(r.agent, r.version or "unknown")].append(r)
    rows = []
    for (agent, version), rs in groups.items():
        costs = [c for c in (pricing.cost(r) for r in rs) if c is not None]
        conf = collections.Counter(r.confidence for r in rs)
        row = {
            "agent": agent,
            "version": version,
            "first_run": min(r.start for r in rs).isoformat(timespec="minutes"),
            "last_run": max(r.start for r in rs).isoformat(timespec="minutes"),
            "runs": len(rs),
            "exact": conf.get("exact", 0),
            "inferred": conf.get("inferred", 0),
            "uncertain": conf.get("uncertain", 0),
            "where": sorted({r.version_path or "?" for r in rs}),
            "models": dict(collections.Counter(r.model for r in rs)),
            "median_total_tokens": median([r.total_tokens for r in rs]),
            "p90_total_tokens": p90([r.total_tokens for r in rs]),
            "median_turns": median([r.turns for r in rs]),
            "median_tool_calls": median([r.tool_calls for r in rs]),
            "median_cost_usd": median(costs),
            "total_cost_usd": sum(costs) if costs else None,
            "priced_runs": len(costs),
        }
        for field in USAGE_FIELDS:
            vals = [r.usage[field] for r in rs]
            row[f"median_{field}"] = median(vals)
            row[f"p90_{field}"] = p90(vals)
        rows.append(row)
    rows.sort(key=lambda r: (AGENTS.index(r["agent"]), r["first_run"]))
    return rows


# --------------------------------------------------------------------------- commands


def cmd_report(args) -> None:
    runs, _, _ = collect(args)
    pricing = Pricing()
    rows = summarise(runs, pricing)
    if args.json:
        json.dump({"pricing_source": pricing.source, "pricing_retrieved": pricing.retrieved, "versions": rows},
                  sys.stdout, indent=2, default=str)
        print()
        return
    if args.csv:
        flat = [{k: (";".join(v) if isinstance(v, list) else json.dumps(v) if isinstance(v, dict) else v)
                 for k, v in row.items()} for row in rows]
        writer = csv.DictWriter(sys.stdout, fieldnames=list(flat[0]) if flat else ["agent"])
        writer.writeheader()
        writer.writerows(flat)
        return
    headers = ["version", "first run", "runs", "e/i/u", "median total", "p90 total",
               "in", "out", "cache read", "cache write", "turns", "median $", "total $"]
    for agent in AGENTS:
        agent_rows = [r for r in rows if r["agent"] == agent]
        if not agent_rows:
            continue
        print(f"\n{agent}")
        table = [[
            r["version"], r["first_run"][:10], str(r["runs"]), f"{r['exact']}/{r['inferred']}/{r['uncertain']}",
            fmt_tokens(r["median_total_tokens"]), fmt_tokens(r["p90_total_tokens"]),
            fmt_tokens(r["median_input_tokens"]), fmt_tokens(r["median_output_tokens"]),
            fmt_tokens(r["median_cache_read_input_tokens"]), fmt_tokens(r["median_cache_creation_input_tokens"]),
            f"{r['median_turns']:g}", fmt_usd(r["median_cost_usd"]), fmt_usd(r["total_cost_usd"]),
        ] for r in agent_rows]
        print_table(headers, table)
    print(f"\nMedians per run. e/i/u = exact / inferred / uncertain attribution. "
          f"$ = API-equivalent at list prices ({pricing.retrieved}), not what your plan is billed.")
    if pricing.unpriced:
        print(f"Runs with unpriced models left out of $: {dict(pricing.unpriced)}")


def cmd_runs(args) -> None:
    runs, _, _ = collect(args)
    pricing = Pricing()
    if args.json:
        out = [{
            "agent_id": r.agent_id, "agent_type": r.agent_type, "start": r.start.isoformat(),
            "project": project_of(r.cwd), "cwd": r.cwd, "branch": r.git_branch, "model": r.model,
            "version": r.version, "definition": r.version_path, "confidence": r.confidence,
            "note": r.attribution_note, "turns": r.turns, "tool_calls": r.tool_calls,
            "wall_seconds": r.wall_seconds, "usage": r.usage, "total_tokens": r.total_tokens,
            "cost_usd": pricing.cost(r), "transcript": str(r.transcript),
        } for r in runs]
        json.dump(out, sys.stdout, indent=2, default=str)
        print()
        return
    headers = ["start", "agent", "project", "version", "conf", "total", "out", "turns", "$"]
    table = [[
        r.start.isoformat(timespec="minutes")[:16], r.agent, project_of(r.cwd), r.version or "unknown",
        r.confidence, fmt_tokens(r.total_tokens), fmt_tokens(r.usage["output_tokens"]), str(r.turns),
        fmt_usd(pricing.cost(r)),
    ] for r in runs]
    print_table(headers, table)


def cmd_versions(args) -> None:
    runs, history, plugin = collect(args)
    store = history.store
    by_version: dict[tuple[str, str], list[Run]] = collections.defaultdict(list)
    for r in runs:
        by_version[(r.agent, r.version or "unknown")].append(r)
    plugin_commits = collections.defaultdict(list)
    for c in plugin.commits:
        for agent, sha in c.shas.items():
            if sha:
                plugin_commits[(agent, sha)].append(c.commit[:12])
    first_seen = history.first_seen()
    for c in plugin.commits:
        for sha in c.shas.values():
            if sha and (sha not in first_seen or c.committed < first_seen[sha][0]):
                first_seen[sha] = (c.committed, f"plugin commit {c.commit[:12]}")
    keys = set(by_version) | set(plugin_commits)
    if args.agent:
        keys = {k for k in keys if k[0] == args.agent}
    for agent in AGENTS:
        agent_keys = sorted((k for k in keys if k[0] == agent),
                            key=lambda k: min((r.start for r in by_version.get(k, [])), default=datetime.max.replace(tzinfo=timezone.utc)))
        if not agent_keys:
            continue
        print(f"\n{agent}")
        for key in agent_keys:
            sha = key[1]
            rs = by_version.get(key, [])
            text = store.get(sha) if sha != "unknown" else None
            size = f"{len(text.encode('utf-8')):,} bytes, {text.count(chr(10))} lines" if text else ""
            first = min((r.start for r in rs), default=None)
            print(f"  {sha}  {len(rs):3} runs, first run {first.isoformat(timespec='minutes')[:16] if first else 'none':16}  {size}")
            if sha in first_seen:
                when, source = first_seen[sha]
                print(f"      first seen {when.isoformat(timespec='minutes')[:16]} in {source}")
            for where in sorted({r.version_path for r in rs if r.version_path}):
                print(f"      {where}")
            if plugin_commits.get(key):
                print(f"      plugin commits: {', '.join(plugin_commits[key])}")


def cmd_diff(args) -> None:
    store = ContentStore()
    texts = []
    for ref in (args.a, args.b):
        matches = store.find(ref)
        if len(matches) != 1:
            sys.exit(f"{ref}: {'no version' if not matches else 'ambiguous: ' + ', '.join(matches)} "
                     f"(run 'report' or 'versions' first to build the version cache)")
        texts.append((matches[0], store.get(matches[0]) or ""))
    (a, ta), (b, tb) = texts
    sys.stdout.writelines(difflib.unified_diff(ta.splitlines(True), tb.splitlines(True), a, b))


def print_table(headers: list[str], rows: list[list[str]]) -> None:
    widths = [max(len(h), *(len(r[i]) for r in rows)) if rows else len(h) for i, h in enumerate(headers)]
    print("  ".join(h.ljust(w) for h, w in zip(headers, widths)))
    print("  ".join("-" * w for w in widths))
    for row in rows:
        print("  ".join(c.ljust(w) for c, w in zip(row, widths)))


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--claude-dir", default=str(CLAUDE_DIR), help="Claude Code config folder (default ~/.claude)")
    parser.add_argument("--repo", default=str(REPO), help="this plugin's git repository")
    sub = parser.add_subparsers(dest="command", required=True)

    def filters(p):
        p.add_argument("--agent", choices=AGENTS)
        p.add_argument("--since", help="only runs starting on or after this date (YYYY-MM-DD)")
        p.add_argument("--project", help="only runs in projects whose name contains this text")

    p = sub.add_parser("report", help="token use per agent and version")
    filters(p)
    fmt = p.add_mutually_exclusive_group()
    fmt.add_argument("--json", action="store_true")
    fmt.add_argument("--csv", action="store_true")
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("runs", help="one line per run, with its version and confidence")
    filters(p)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_runs)

    p = sub.add_parser("versions", help="every version of each agent, with where it came from")
    filters(p)
    p.set_defaults(func=cmd_versions)

    p = sub.add_parser("diff", help="unified diff of two versions (prefixes are fine)")
    p.add_argument("a")
    p.add_argument("b")
    p.set_defaults(func=cmd_diff)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
