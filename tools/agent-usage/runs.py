"""Collect subagent runs of the panda01 agents from Claude Code transcripts.

Claude Code stores each subagent run as
``<projects>/<project>/<session>/subagents/agent-<id>.jsonl`` with a sibling
``agent-<id>.meta.json`` that names the agent type.  This module reads those
files (never writes them) and sums the token usage of each run.
"""

from __future__ import annotations

import collections
import dataclasses
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator

AGENTS = ("planner", "implementer", "manual-verifier", "simplify")
PLUGIN_NAME = "panda01-agents"

USAGE_FIELDS = (
    "input_tokens",
    "output_tokens",
    "cache_read_input_tokens",
    "cache_creation_input_tokens",
    "cache_write_5m_tokens",
    "cache_write_1h_tokens",
)


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


@dataclasses.dataclass
class Message:
    """One API response, after merging the transcript lines that share its id."""

    model: str
    usage: dict[str, int]


@dataclasses.dataclass
class Run:
    agent_id: str
    agent_type: str  # as recorded, e.g. "planner" or "panda01-agents:planner"
    agent: str  # base name, e.g. "planner"
    scope: str  # "plugin" or "local" (project or user .claude/agents)
    session_id: str
    transcript: Path
    session_transcript: Path
    cwd: str | None
    git_branch: str | None
    start: datetime | None
    end: datetime | None
    messages: list[Message]
    tool_calls: int
    usage: dict[str, int]
    model: str | None
    # Filled in by attribution.
    version: str | None = None
    version_path: str | None = None
    confidence: str | None = None
    attribution_note: str | None = None

    @property
    def turns(self) -> int:
        return len(self.messages)

    @property
    def total_tokens(self) -> int:
        u = self.usage
        return (
            u["input_tokens"]
            + u["output_tokens"]
            + u["cache_read_input_tokens"]
            + u["cache_creation_input_tokens"]
        )

    @property
    def wall_seconds(self) -> float | None:
        if self.start and self.end:
            return (self.end - self.start).total_seconds()
        return None


def split_agent_type(agent_type: str) -> tuple[str, str] | None:
    """Return (base name, scope) for one of our agents, or None."""
    if agent_type in AGENTS:
        return agent_type, "local"
    prefix = PLUGIN_NAME + ":"
    if agent_type.startswith(prefix) and agent_type[len(prefix):] in AGENTS:
        return agent_type[len(prefix):], "plugin"
    return None


def _usage_of(raw: dict) -> dict[str, int]:
    out = {k: int(raw.get(k) or 0) for k in USAGE_FIELDS[:4]}
    split = raw.get("cache_creation")
    if isinstance(split, dict):
        out["cache_write_5m_tokens"] = int(split.get("ephemeral_5m_input_tokens") or 0)
        out["cache_write_1h_tokens"] = int(split.get("ephemeral_1h_input_tokens") or 0)
    else:
        # No split recorded: Claude Code's default cache lifetime is 5 minutes.
        out["cache_write_5m_tokens"] = out["cache_creation_input_tokens"]
        out["cache_write_1h_tokens"] = 0
    return out


def read_jsonl(path: Path) -> Iterator[dict]:
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(record, dict):
                yield record


def parse_run(meta_path: Path) -> Run | None:
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    agent_type = meta.get("agentType") or ""
    split = split_agent_type(agent_type)
    if split is None:
        return None
    transcript = meta_path.with_name(meta_path.name[: -len(".meta.json")] + ".jsonl")
    if not transcript.exists():
        return None
    agent, scope = split

    # A response is written as one line per content block, all with the same
    # message id and usage; the last line has the final output count.  Keep the
    # largest value of each field so every response is counted once.
    by_id: dict[str, Message] = {}
    order: list[str] = []
    tool_ids: set[str] = set()
    times: list[datetime] = []
    cwd = branch = session_id = None
    for record in read_jsonl(transcript):
        ts = parse_time(record.get("timestamp"))
        if ts:
            times.append(ts)
        cwd = cwd or record.get("cwd")
        branch = branch or record.get("gitBranch")
        session_id = session_id or record.get("sessionId")
        msg = record.get("message")
        if record.get("type") != "assistant" or not isinstance(msg, dict):
            continue
        for block in msg.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("id"):
                tool_ids.add(block["id"])
        mid, raw = msg.get("id"), msg.get("usage")
        if not mid or not isinstance(raw, dict):
            continue
        usage = _usage_of(raw)
        if mid in by_id:
            prev = by_id[mid].usage
            for k in USAGE_FIELDS:
                prev[k] = max(prev[k], usage[k])
        else:
            by_id[mid] = Message(model=msg.get("model") or "unknown", usage=usage)
            order.append(mid)

    messages = [by_id[m] for m in order if by_id[m].model != "<synthetic>"]
    total = {k: sum(m.usage[k] for m in messages) for k in USAGE_FIELDS}
    models = collections.Counter(m.model for m in messages)
    session_dir = meta_path.parent.parent  # <project>/<session>/subagents/..
    session_id = session_id or session_dir.name
    return Run(
        agent_id=meta_path.name[len("agent-"): -len(".meta.json")],
        agent_type=agent_type,
        agent=agent,
        scope=scope,
        session_id=session_id,
        transcript=transcript,
        session_transcript=session_dir.parent / f"{session_dir.name}.jsonl",
        cwd=cwd,
        git_branch=branch,
        start=min(times) if times else None,
        end=max(times) if times else None,
        messages=messages,
        tool_calls=len(tool_ids),
        usage=total,
        model=models.most_common(1)[0][0] if models else meta.get("model"),
    )


def find_runs(projects_dir: Path) -> Iterable[Run]:
    for meta_path in sorted(projects_dir.glob("*/*/subagents/agent-*.meta.json")):
        run = parse_run(meta_path)
        if run is not None:
            yield run


_session_start_cache: dict[Path, datetime | None] = {}


def session_start(run: Run) -> datetime | None:
    """When the parent Claude Code session began (plugins load at that point)."""
    path = run.session_transcript
    if path not in _session_start_cache:
        first = None
        if path.exists():
            for record in read_jsonl(path):
                ts = parse_time(record.get("timestamp"))
                if ts:
                    first = ts
                    break
        _session_start_cache[path] = first
    return _session_start_cache[path] or run.start


def utc_from_epoch(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds, tz=timezone.utc)
