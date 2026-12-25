"""Tests for the version-bump check.

Run from the repository root:  python3 -m unittest discover -s tools/ci/tests
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "check_version.py"
sys.path.insert(0, str(SCRIPT.parent))

from check_version import is_dev_only, problems, semver_key  # noqa: E402

MARKET = {"plugins": [{"name": "panda01-agents", "source": "./"}]}


class Semver(unittest.TestCase):
    def test_precedence_follows_the_spec(self):
        ordered = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta", "1.0.0-beta.2",
                   "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0", "1.0.1", "1.1.0", "2.0.0", "10.0.0"]
        self.assertEqual(sorted(ordered, key=semver_key), ordered)
        self.assertEqual(semver_key("1.0.0+build.5"), semver_key("1.0.0"))

    def test_anything_else_is_rejected(self):
        for bad in ("1.0", "v1.0.0", "01.0.0", "1.0.0-", "abc"):
            with self.assertRaises(ValueError, msg=bad):
                semver_key(bad)


class Problems(unittest.TestCase):
    def check(self, version, base, changed, market=MARKET):
        return problems({"version": version} if version else {}, market, base, changed)

    def test_shipped_change_needs_a_bump(self):
        self.assertEqual(self.check("1.0.1", "1.0.0", ["agents/planner.md"]), [])
        found = self.check("1.0.0", "1.0.0", ["agents/planner.md", "README.md"])
        self.assertEqual(len(found), 1)
        self.assertIn("agents/planner.md", found[0])
        self.assertNotIn("README.md", found[0])

    def test_dev_only_change_needs_no_bump(self):
        self.assertTrue(all(is_dev_only(p) for p in
                            ("tools/ci/check_version.py", ".github/workflows/ci.yml", ".claude/CLAUDE.md",
                             "AI_JOURNAL.md", "README.md")))
        self.assertFalse(is_dev_only("agents/README.md"))  # only the root README is dev-only
        self.assertEqual(self.check("1.0.0", "1.0.0", ["tools/agent-usage/versions.py", "AI_JOURNAL.md"]), [])

    def test_first_version_needs_no_earlier_one(self):
        self.assertEqual(self.check("1.0.0", None, ["agents/planner.md"]), [])

    def test_missing_or_malformed_version_fails(self):
        self.assertIn("no \"version\"", self.check(None, "1.0.0", [])[0])
        self.assertIn("not a semantic version", self.check("1.0", "1.0.0", [])[0])

    def test_version_never_goes_down(self):
        self.assertIn("went down", self.check("1.0.0", "1.2.0", [])[0])

    def test_marketplace_entry_must_not_set_a_version(self):
        market = {"plugins": [{"name": "panda01-agents", "source": "./", "version": "1.0.0"}]}
        self.assertIn("marketplace.json", self.check("1.0.0", "1.0.0", [], market)[0])


class OnARepository(unittest.TestCase):
    """The script end to end, against the branch layouts CI runs on."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name)
        self.git("init", "-q", "-b", "master")
        self.first = self.commit("1.0.0", "plan v1")

    def tearDown(self):
        self._tmp.cleanup()

    def git(self, *args):
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
        return subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, text=True,
                              env=env, check=True).stdout.strip()

    def commit(self, version, planner):
        (self.repo / ".claude-plugin").mkdir(exist_ok=True)
        (self.repo / ".claude-plugin" / "plugin.json").write_text(
            json.dumps({"name": "panda01-agents", "version": version}), encoding="utf-8")
        (self.repo / ".claude-plugin" / "marketplace.json").write_text(json.dumps(MARKET), encoding="utf-8")
        (self.repo / "agents").mkdir(exist_ok=True)
        (self.repo / "agents" / "planner.md").write_text(planner, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", planner)
        return self.git("rev-parse", "HEAD")

    def run_check(self, *args):
        done = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.repo, capture_output=True, text=True)
        return done.returncode, done.stdout + done.stderr

    def test_a_branch_needs_one_bump_in_total_not_one_per_push(self):
        self.git("checkout", "-q", "-b", "feature")
        self.commit("1.1.0", "plan v2")
        pushed = self.git("rev-parse", "HEAD")
        self.commit("1.1.0", "plan v3")  # a second push, no new bump
        code, out = self.run_check("--branch", "feature", "--default-branch", "master", "--before", pushed)
        self.assertEqual(code, 0, out)

    def test_an_unbumped_push_to_the_default_branch_fails(self):
        self.commit("1.0.0", "plan v2")
        code, out = self.run_check("--branch", "master", "--default-branch", "master", "--before", self.first)
        self.assertEqual(code, 1, out)
        self.assertIn("agents/planner.md", out)

    def test_without_a_before_commit_the_parent_is_used(self):
        self.commit("1.0.1", "plan v2")
        code, out = self.run_check("--branch", "master", "--default-branch", "master", "--before", "0" * 40)
        self.assertEqual(code, 0, out)
        self.assertIn("version 1.0.0", out)


if __name__ == "__main__":
    unittest.main()
