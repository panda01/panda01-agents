"""Tests for the agent token-usage report, on small made-up transcripts.

Run from the repository root:  python3 -m unittest discover -s tools/agent-usage/tests
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent_usage import Pricing, p90  # noqa: E402
from runs import parse_run  # noqa: E402
from versions import (  # noqa: E402
    CONFIRM, EXACT, ContentStore, History, Observation, PluginCommit, PluginHistory,
    Timeline, content_id, plugin_version, scan_transcript,
)

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def at(minutes: int) -> datetime:
    return T0 + timedelta(minutes=minutes)


def iso(minutes: int) -> str:
    return at(minutes).isoformat().replace("+00:00", "Z")


def write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")


class TempCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.store = ContentStore(self.tmp / "store")

    def tearDown(self):
        self._tmp.cleanup()


def assistant(mid: str, minute: int, usage: dict, blocks=None, model="claude-sonnet-5-6") -> dict:
    return {
        "type": "assistant", "timestamp": iso(minute), "sessionId": "s1", "cwd": "/work/app",
        "message": {"id": mid, "model": model, "usage": usage, "content": blocks or []},
    }


class RunParsing(TempCase):
    def make_run(self, records, agent_type="panda01-agents:implementer"):
        sub = self.tmp / "projects" / "-work-app" / "s1" / "subagents"
        write_jsonl(sub / "agent-a1.jsonl", records)
        (sub / "agent-a1.meta.json").write_text(json.dumps({"agentType": agent_type}), encoding="utf-8")
        return parse_run(sub / "agent-a1.meta.json")

    def test_lines_sharing_a_message_id_are_counted_once(self):
        u = {"input_tokens": 10, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 200,
             "cache_creation": {"ephemeral_5m_input_tokens": 200, "ephemeral_1h_input_tokens": 0}}
        run = self.make_run([
            {"type": "user", "timestamp": iso(0), "sessionId": "s1", "cwd": "/work/app", "message": {"role": "user"}},
            # One response written as three lines (thinking, text, tool_use); output grows on the last.
            assistant("m1", 1, {**u, "output_tokens": 5}),
            assistant("m1", 1, {**u, "output_tokens": 5}),
            assistant("m1", 1, {**u, "output_tokens": 40}, [{"type": "tool_use", "id": "t1"}]),
            assistant("m2", 2, {**u, "output_tokens": 7}),
            assistant("m3", 3, {"input_tokens": 0, "output_tokens": 0}, model="<synthetic>"),
        ])
        self.assertEqual(run.agent, "implementer")
        self.assertEqual(run.scope, "plugin")
        self.assertEqual(run.turns, 2)
        self.assertEqual(run.tool_calls, 1)
        self.assertEqual(run.usage["output_tokens"], 47)
        self.assertEqual(run.usage["input_tokens"], 20)
        self.assertEqual(run.usage["cache_read_input_tokens"], 2000)
        self.assertEqual(run.usage["cache_write_5m_tokens"], 400)
        self.assertEqual(run.total_tokens, 20 + 47 + 2000 + 400)
        self.assertEqual(run.start, at(0))

    def test_other_agents_are_ignored(self):
        self.assertIsNone(self.make_run([assistant("m1", 1, {"output_tokens": 1})], agent_type="general-purpose"))
        self.assertIsNone(self.make_run([assistant("m1", 1, {"output_tokens": 1})], agent_type="other-plugin:planner"))

    def test_cost_uses_long_prompt_rates_per_message(self):
        run = self.make_run([
            assistant("m1", 1, {"input_tokens": 1_000_000, "output_tokens": 0}, model="claude-haiku-5-5"),
            assistant("m2", 2, {"input_tokens": 50_000, "output_tokens": 0}, model="claude-haiku-5-5"),
        ])
        cost = Pricing().cost(run)
        self.assertAlmostEqual(cost, 1.0 * 0.50 + 0.05 * 0.10)


class TranscriptScan(TempCase):
    AGENT = "/work/app/.claude/agents/planner.md"

    def test_write_edit_read_and_backups_become_observations(self):
        fh = self.tmp / "file-history"
        (fh / "s1").mkdir(parents=True)
        (fh / "s1" / "abc@v1").write_text("one\n", encoding="utf-8")
        path = self.tmp / "s1.jsonl"
        write_jsonl(path, [
            {"type": "file-history-snapshot", "snapshot": {"trackedFileBackups": {
                ".claude/agents/planner.md": {"backupFileName": "abc@v1", "backupTime": iso(1),
                                              "realParentDir": "/work/app/.claude/agents"}}}},
            {"type": "file-history-delta", "trackingPath": ".claude/agents/planner.md",
             "backup": {"backupFileName": None, "backupTime": iso(0), "realParentDir": "/work/app/.claude/agents"}},
            {"type": "user", "timestamp": iso(2), "toolUseResult": {"type": "create", "filePath": self.AGENT, "content": "two\n"}},
            {"type": "user", "timestamp": iso(3), "toolUseResult": {"filePath": self.AGENT, "oldString": "two", "newString": "three"}},
            {"type": "user", "timestamp": iso(4), "toolUseResult": {"type": "text", "file": {
                "filePath": self.AGENT, "content": "three", "startLine": 1, "numLines": 1, "totalLines": 1}}},
            # A partial read says nothing about the whole file.
            {"type": "user", "timestamp": iso(5), "toolUseResult": {"type": "text", "file": {
                "filePath": self.AGENT, "content": "x", "startLine": 2, "numLines": 1, "totalLines": 9}}},
            {"type": "user", "timestamp": iso(6), "toolUseResult": {"filePath": "/work/app/src/a.md", "oldString": "a", "newString": "b"}},
        ])
        obs = scan_transcript(path, self.store, fh)
        kinds = [(o.kind, o.absent) for o in sorted(obs, key=lambda o: o.time)]
        self.assertEqual(kinds, [("snapshot", True), ("snapshot", False), ("write", True), ("write", False), ("edit", False), ("read", False)])
        read = [o for o in obs if o.kind == "read"][0]
        self.assertEqual(read.sha, content_id("three\n"))  # Read drops the final newline; ids still match


class Timelines(TempCase):
    P = "/work/app/.claude/agents/planner.md"

    def obs(self, minute, kind, timing, text=None, absent=False, old=None, new=None):
        return Observation(self.P, at(minute), kind, timing, sha=self.store.put(text) if text else None,
                           absent=absent, old=old, new=new, source="test")

    def test_edit_replay_produces_the_edited_content(self):
        tl = Timeline(self.P, [
            self.obs(0, "write", EXACT, "alpha\nbeta\n"),
            self.obs(5, "edit", EXACT, old="beta", new="gamma"),
        ], self.store)
        seg = tl.at(at(6))
        self.assertEqual((seg.state, seg.confidence), ("content", "exact"))
        self.assertEqual(seg.sha, content_id("alpha\ngamma\n"))
        self.assertEqual(tl.at(at(3)).sha, content_id("alpha\nbeta\n"))
        self.assertEqual(tl.at(at(-1)).state, "unknown")

    def test_snapshot_mismatch_marks_the_gap_uncertain(self):
        tl = Timeline(self.P, [
            self.obs(0, "write", EXACT, "v1"),
            self.obs(10, "read", CONFIRM, "v1"),  # still v1 here
            self.obs(20, "snapshot", CONFIRM, "v2"),  # changed by hand somewhere in 10..20
        ], self.store)
        self.assertEqual(tl.at(at(5)).confidence, "exact")
        gap = tl.at(at(15))
        self.assertEqual((gap.sha, gap.confidence, gap.alternative), (content_id("v1"), "uncertain", content_id("v2")))
        self.assertEqual((tl.at(at(25)).sha, tl.at(at(25)).confidence), (content_id("v2"), "exact"))

    def test_edit_that_does_not_apply_leaves_content_unknown(self):
        tl = Timeline(self.P, [
            self.obs(0, "write", EXACT, "v1 text"),
            self.obs(10, "edit", EXACT, old="not there", new="x"),
            self.obs(30, "read", CONFIRM, "v3"),
        ], self.store)
        self.assertEqual(tl.at(at(5)).confidence, "uncertain")  # some change before minute 10 went unseen
        self.assertEqual(tl.at(at(20)).state, "unknown")
        self.assertEqual(tl.at(at(31)).sha, content_id("v3"))

    def test_exact_change_needs_no_gap(self):
        tl = Timeline(self.P, [self.obs(0, "write", EXACT, "v1"), self.obs(10, "write", EXACT, "v2")], self.store)
        self.assertEqual(tl.at(at(9)).confidence, "exact")
        self.assertEqual(tl.at(at(9)).sha, content_id("v1"))


class LocalResolution(TempCase):
    def test_closest_definition_wins_and_unknown_closer_file_casts_doubt(self):
        projects = self.tmp / "projects"
        project_file = "/nowhere/app/.claude/agents/planner.md"
        user_dir = self.tmp / "home" / ".claude" / "agents"
        write_jsonl(projects / "p" / "s1.jsonl", [
            {"type": "user", "timestamp": iso(0), "toolUseResult": {"type": "update", "filePath": str(user_dir / "planner.md"), "content": "user"}},
            {"type": "user", "timestamp": iso(10), "toolUseResult": {"type": "update", "filePath": project_file, "content": "project"}},
        ])
        h = History(projects, self.tmp / "fh", self.store, user_agents=user_dir, index_cache=self.tmp / "idx.json")
        sha, path, conf, _ = h.attribute("planner", "/nowhere/app", None, at(20))
        self.assertEqual((sha, path, conf), (content_id("project"), project_file, "exact"))
        # Before the project file is known, the user file is used, but doubtfully.
        sha, path, conf, _ = h.attribute("planner", "/nowhere/app", None, at(5))
        self.assertEqual((sha, path, conf), (content_id("user"), str(user_dir / "planner.md"), "uncertain"))


class PluginAttribution(unittest.TestCase):
    def commit(self, name, committed, available, evidence, sha):
        return PluginCommit(name * 40, committed, available, evidence, {"planner": sha, "implementer": None,
                                                                       "manual-verifier": None, "simplify": None})

    def setUp(self):
        self.history = PluginHistory([
            self.commit("a", at(0), at(5), "cache folder", "sha_a"),
            self.commit("b", at(100), at(200), "cache folder", "sha_b"),
        ])

    def test_session_gets_the_version_on_disk_when_it_started(self):
        sha, commit, conf, _ = self.history.attribute("planner", at(150), at(160))
        self.assertEqual((sha, conf), ("sha_a", "inferred"))  # b was published but not yet installed
        sha, commit, conf, _ = self.history.attribute("planner", at(10), at(20))
        self.assertEqual((sha, conf), ("sha_a", "exact"))
        sha, commit, conf, _ = self.history.attribute("planner", at(250), at(260))
        self.assertEqual((sha, conf), ("sha_b", "exact"))

    def test_only_versions_that_define_the_agent_count(self):
        sha, _, conf, note = self.history.attribute("simplify", at(250), at(260))
        self.assertEqual((sha, conf), (None, "uncertain"))
        self.assertIn("no published commit", note)


class PluginVersions(TempCase):
    """A plugin repository that moves from versionless commits to a pinned version."""

    def setUp(self):
        super().setUp()
        self.repo = self.tmp / "repo"
        self.plugins = self.tmp / "plugins"
        self.repo.mkdir()
        self.git("init", "-q")
        # minute, plugin.json version (None: no field), planner text
        self.c1 = self.publish(0, None, "plan v1")
        self.c2 = self.publish(10, "1.0.0", "plan v2")
        self.c3 = self.publish(20, "1.0.0", "plan v3")  # changed without a bump
        self.c4 = self.publish(30, "1.1.0", "plan v4")

    def git(self, *args, minute=0):
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
               "GIT_AUTHOR_DATE": iso(minute), "GIT_COMMITTER_DATE": iso(minute)}
        done = subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, text=True,
                              env=env, check=True)
        return done.stdout.strip()

    def publish(self, minute, version, planner, market_version=None):
        manifest = {"name": "panda01-agents", **({"version": version} if version else {})}
        entry = {"name": "panda01-agents", "source": "./", **({"version": market_version} if market_version else {})}
        (self.repo / ".claude-plugin").mkdir(exist_ok=True)
        (self.repo / ".claude-plugin" / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
        (self.repo / ".claude-plugin" / "marketplace.json").write_text(json.dumps({"plugins": [entry]}), encoding="utf-8")
        (self.repo / "agents").mkdir(exist_ok=True)
        (self.repo / "agents" / "planner.md").write_text(planner, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", f"minute {minute}", minute=minute)
        return self.git("rev-parse", "HEAD")

    def load(self, installs=None):
        if installs is not None:
            self.plugins.mkdir(exist_ok=True)
            (self.plugins / "installed_plugins.json").write_text(
                json.dumps({"plugins": {"panda01-agents@panda01": installs}}), encoding="utf-8")
        history = PluginHistory.load(self.repo, self.store, plugins_dir=self.plugins)
        return {c.commit: c for c in history.commits}, history

    def test_a_pinned_version_is_published_by_the_commit_that_introduced_it(self):
        commits, history = self.load()
        self.assertEqual([commits[c].version for c in (self.c1, self.c2, self.c3, self.c4)],
                         [self.c1[:12], "1.0.0", "1.0.0", "1.1.0"])
        self.assertEqual([commits[c].published for c in (self.c1, self.c2, self.c3, self.c4)],
                         [True, True, False, True])
        # An update stays on 1.0.0 as introduced; the unbumped change is only doubt.
        sha, commit, conf, note = history.attribute("planner", at(25), at(26))
        self.assertEqual((sha, commit, conf), (content_id("plan v2"), self.c2, "inferred"))
        self.assertIn("1.0.0 at", note)
        self.assertIn(content_id("plan v3"), note)

    def test_an_install_record_names_the_exact_commit_of_a_version(self):
        commits, history = self.load([{"version": "1.0.0", "installedAt": iso(22), "gitCommitSha": self.c3}])
        self.assertEqual((commits[self.c2].published, commits[self.c3].published), (False, True))
        self.assertEqual((commits[self.c3].evidence, commits[self.c3].available), ("install record", at(22)))
        sha, commit, conf, _ = history.attribute("planner", at(25), at(26))
        self.assertEqual((sha, commit, conf), (content_id("plan v3"), self.c3, "exact"))

    def test_a_cache_folder_named_by_the_version_dates_it(self):
        (self.plugins / "cache" / "panda01" / "panda01-agents" / "1.1.0").mkdir(parents=True)
        commits, _ = self.load()
        self.assertEqual(commits[self.c4].evidence, "cache folder")
        self.assertEqual(commits[self.c2].evidence, "commit time")

    def test_plugin_json_comes_before_the_marketplace_entry(self):
        both = self.publish(40, "2.0.0", "plan v5", market_version="9.9.9")
        entry_only = self.publish(50, None, "plan v6", market_version="3.0.0")
        self.assertEqual(plugin_version(self.repo, both, "panda01-agents"), "2.0.0")
        self.assertEqual(plugin_version(self.repo, entry_only, "panda01-agents"), "3.0.0")
        self.assertEqual(plugin_version(self.repo, self.c1, "panda01-agents"), self.c1[:12])


class Stats(unittest.TestCase):
    def test_p90_is_nearest_rank(self):
        self.assertEqual(p90(list(range(1, 11))), 9)
        self.assertEqual(p90([5]), 5)
        self.assertIsNone(p90([]))


if __name__ == "__main__":
    unittest.main()
