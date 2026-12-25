"""Rebuild which content each agent definition file had at any moment.

No transcript records the agent text a run used, so the history of every
definition file is pieced together from evidence on this machine:

* git history of the repository the file lives in (read-only ``git log``/``git show``)
* Claude Code file-history backups (``~/.claude/file-history``), indexed by
  ``file-history-snapshot`` / ``file-history-delta`` transcript lines
* Write, Edit and full Read results recorded in transcripts
* the file as it is on disk now (content from its mtime on)

Each distinct content is a *version*, named by the first 12 hex digits of the
sha256 of its normalised text.  Plugin runs use this repository's commits
instead (see :class:`PluginHistory`).
"""

from __future__ import annotations

import bisect
import dataclasses
import hashlib
import json
import os
import re
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable

from runs import AGENTS, parse_time, utc_from_epoch

HOME = Path.home()
CACHE_DIR = HOME / ".cache" / "panda01-agents"
AGENT_FILE_RE = re.compile(
    r"/\.claude/agents/(?:[^/]+/)*(" + "|".join(map(re.escape, AGENTS)) + r")\.md$"
)

# How much an observation tells us about *when* the content changed.
EXACT = "exact"  # the change happened at this moment (Write, Edit, file mtime)
CONFIRM = "confirm"  # the content was seen at this moment; it may have changed earlier


# --------------------------------------------------------------------------- content


def normalise(text: str) -> str:
    """Make content comparable across sources (Read drops the final newline)."""
    text = text.replace("\r\n", "\n")
    return text.rstrip("\n") + "\n"


def content_id(text: str) -> str:
    return hashlib.sha256(normalise(text).encode("utf-8")).hexdigest()[:12]


class ContentStore:
    """Keeps every version's text under ``~/.cache/panda01-agents/versions``."""

    def __init__(self, root: Path = CACHE_DIR / "versions"):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def put(self, text: str) -> str:
        sha = content_id(text)
        path = self.root / f"{sha}.md"
        if not path.exists():
            path.write_text(normalise(text), encoding="utf-8")
        return sha

    def get(self, sha: str) -> str | None:
        path = self.root / f"{sha}.md"
        return path.read_text(encoding="utf-8") if path.exists() else None

    def find(self, prefix: str) -> list[str]:
        return sorted(p.stem for p in self.root.glob(f"{prefix}*.md"))


# --------------------------------------------------------------------------- observations


@dataclasses.dataclass
class Observation:
    path: str
    time: datetime
    kind: str  # git, git-inferred, snapshot, write, read, edit, disk
    timing: str  # EXACT or CONFIRM
    sha: str | None = None  # content seen; None with absent=True means "no file"
    absent: bool = False
    old: str | None = None  # Edit only
    new: str | None = None
    replace_all: bool = False
    source: str = ""

    def key(self) -> tuple:
        return (self.path, self.time.isoformat(), self.kind, self.sha, self.absent, self.old, self.new)


def _agent_path(path: str | None) -> str | None:
    if path and AGENT_FILE_RE.search(path):
        return os.path.normpath(path)
    return None


def scan_transcript(path: Path, store: ContentStore, file_history: Path) -> list[Observation]:
    """Every recorded touch of an agent definition file in one transcript."""
    out: list[Observation] = []
    session_id = path.stem if path.parent.name != "subagents" else path.parent.parent.name
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if ".claude/agents" not in line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(rec, dict):
                continue
            kind = rec.get("type")
            sid = rec.get("sessionId") or session_id
            if kind == "file-history-snapshot":
                snap = rec.get("snapshot") or {}
                for tracking, backup in (snap.get("trackedFileBackups") or {}).items():
                    out.extend(_backup_obs(tracking, backup, sid, store, file_history))
                continue
            if kind == "file-history-delta":
                out.extend(_backup_obs(rec.get("trackingPath"), rec.get("backup"), sid, store, file_history))
                continue
            result = rec.get("toolUseResult")
            when = parse_time(rec.get("timestamp"))
            if kind != "user" or not isinstance(result, dict) or when is None:
                continue
            src = f"{path.name}"
            if "file" in result and isinstance(result["file"], dict):  # Read
                f = result["file"]
                target = _agent_path(f.get("filePath"))
                total, start, num = f.get("totalLines"), f.get("startLine"), f.get("numLines")
                if target and isinstance(f.get("content"), str) and start in (0, 1) and total and num and num >= total:
                    out.append(Observation(target, when, "read", CONFIRM, sha=store.put(f["content"]), source=src))
                continue
            target = _agent_path(result.get("filePath"))
            if not target:
                continue
            if result.get("type") in ("create", "update") and isinstance(result.get("content"), str):  # Write
                if result["type"] == "create":
                    out.append(Observation(target, when - timedelta(microseconds=1), "write", EXACT, absent=True, source=src))
                out.append(Observation(target, when, "write", EXACT, sha=store.put(result["content"]), source=src))
            elif isinstance(result.get("edits"), list):  # MultiEdit
                for i, e in enumerate(result["edits"]):
                    out.append(Observation(
                        target, when + timedelta(microseconds=i), "edit", EXACT,
                        old=e.get("old_string"), new=e.get("new_string"),
                        replace_all=bool(e.get("replace_all")), source=src))
            elif "oldString" in result and "newString" in result:  # Edit
                out.append(Observation(
                    target, when, "edit", EXACT, old=result["oldString"], new=result["newString"],
                    replace_all=bool(result.get("replaceAll")), source=src))
    return out


def _backup_obs(tracking, backup, session_id, store, file_history) -> list[Observation]:
    if not tracking or not isinstance(backup, dict):
        return []
    parent = backup.get("realParentDir")
    full = os.path.join(parent, os.path.basename(tracking)) if parent else tracking
    target = _agent_path(full) if os.path.isabs(full) else None
    when = parse_time(backup.get("backupTime"))
    if not target or when is None:
        return []
    name = backup.get("backupFileName")
    if name is None:  # Claude Code records a null backup when the file did not exist
        return [Observation(target, when, "snapshot", CONFIRM, absent=True, source=f"file-history/{session_id}")]
    blob = file_history / session_id / name
    if not blob.exists():
        return []
    text = blob.read_text(encoding="utf-8", errors="replace")
    return [Observation(target, when, "snapshot", CONFIRM, sha=store.put(text), source=f"file-history/{session_id}/{name}")]


class TranscriptIndex:
    """All observations from all transcripts, cached by transcript size and mtime."""

    def __init__(self, projects_dir: Path, store: ContentStore, file_history: Path,
                 cache_file: Path = CACHE_DIR / "scan-index.json"):
        self.projects_dir, self.store, self.file_history = projects_dir, store, file_history
        self.cache_file = cache_file

    def load(self) -> list[Observation]:
        cache: dict = {}
        if self.cache_file.exists():
            try:
                cache = json.loads(self.cache_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                cache = {}
        if cache.get("_format") != 1:
            cache = {"_format": 1, "files": {}}
        files = cache["files"]
        fresh: dict = {}
        result: list[Observation] = []
        for path in sorted(self.projects_dir.glob("**/*.jsonl")):
            try:
                st = path.stat()
            except OSError:
                continue
            stamp = [st.st_size, st.st_mtime]
            entry = files.get(str(path))
            if entry and entry["stamp"] == stamp and all(
                o.get("sha") is None or (self.store.root / f"{o['sha']}.md").exists() for o in entry["obs"]
            ):
                obs = [_obs_from_json(o) for o in entry["obs"]]
            else:
                obs = scan_transcript(path, self.store, self.file_history)
            fresh[str(path)] = {"stamp": stamp, "obs": [_obs_to_json(o) for o in obs]}
            result.extend(obs)
        self.cache_file.parent.mkdir(parents=True, exist_ok=True)
        self.cache_file.write_text(json.dumps({"_format": 1, "files": fresh}), encoding="utf-8")
        seen, unique = set(), []
        for o in result:
            if o.key() not in seen:
                seen.add(o.key())
                unique.append(o)
        return unique


def _obs_to_json(o: Observation) -> dict:
    d = dataclasses.asdict(o)
    d["time"] = o.time.isoformat()
    return d


def _obs_from_json(d: dict) -> Observation:
    d = dict(d)
    d["time"] = datetime.fromisoformat(d["time"])
    return Observation(**d)


# --------------------------------------------------------------------------- git and disk


def git(args: list[str], cwd: Path) -> str | None:
    """Run a read-only git command; None when it fails."""
    try:
        done = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def worktree_top(path: Path) -> tuple[Path | None, bool]:
    """The git working-tree root a path belongs to, and whether git still works there.

    The second value is False for a linked worktree that was deleted, or whose
    metadata was pruned (its folder survives with a dangling ``.git`` file).
    A deleted worktree's root is found from its surviving siblings (other
    worktrees in the same folder), or from the ``.../worktrees/<name>`` layout
    that worktree tools use.
    """
    probe = path
    while not probe.exists():
        if probe.parent == probe:
            return None, False
        probe = probe.parent
    if probe != path:
        gone_child = path.relative_to(probe).parts[0]
        siblings = [p for p in probe.iterdir() if p.is_dir() and (p / ".git").exists()] if probe.is_dir() else []
        if siblings or probe.name == "worktrees":
            return probe / gone_child, False
    start = probe if probe.is_dir() else probe.parent
    top = git(["rev-parse", "--show-toplevel"], start)
    if top:
        return Path(top.strip()), True
    for d in [start, *start.parents]:  # a worktree git no longer recognises
        if (d / ".git").is_file():
            return d, False
    return None, False


def _repo_from_gitfile(top: Path) -> Path | None:
    """``gitdir: /repo/.git/worktrees/<name>`` in a worktree's .git file -> /repo."""
    gitfile = top / ".git"
    if not gitfile.is_file():
        return None
    try:
        line = gitfile.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    marker = "/.git/worktrees/"
    if line.startswith("gitdir:") and marker in line:
        repo = Path(line[len("gitdir:"):].strip().split(marker)[0])
        return repo if (repo / ".git").is_dir() else None
    return None


def main_repo_for(path: Path) -> Path | None:
    """The main checkout behind a working directory, even a deleted worktree."""
    top, git_ok = worktree_top(path)
    if top is None:
        return None
    if git_ok:
        common = git(["rev-parse", "--path-format=absolute", "--git-common-dir"], top)
        if common:
            common_path = Path(common.strip())
            return common_path.parent if common_path.name == ".git" else common_path
        return top
    repo = _repo_from_gitfile(top)
    if repo:
        return repo
    for sibling in sorted(top.parent.iterdir()) if top.parent.is_dir() else []:
        if sibling != top and (sibling / ".git").exists():
            repo = main_repo_for(sibling)
            if repo:
                return repo
    # .../<repo>/.dispatcher/worktrees/<name>: the repo is an ancestor
    for ancestor in top.parents:
        if (ancestor / ".git").is_dir():
            return ancestor
    return None


def git_observations(path: Path, branch: str | None, store: ContentStore) -> list[Observation]:
    """Content of ``path`` at each first-parent commit that changed it."""
    top, git_ok = worktree_top(path)
    if top is None:
        return []
    if git_ok:
        repo, ref, kind, label = top, "HEAD", "git", ""
    else:
        # The worktree is gone (or pruned): read its branch from the main
        # checkout, or the main checkout's own history when the branch is gone too.
        repo = main_repo_for(path)
        if repo is None:
            return []
        has_branch = branch and git(["rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"], repo)
        ref = branch if has_branch else "HEAD"
        kind, label = "git-inferred", f" ({branch} branch)" if has_branch else " (main checkout's HEAD)"
    rel = str(path.relative_to(top))
    log = git(["log", "--first-parent", "--format=%H%x09%ct%x09%P", ref, "--", rel], repo)
    out: list[Observation] = []
    for line in (log or "").splitlines():
        commit, ts, parents = line.split("\t")
        # A merge writes the files as it commits, so the change happened then.
        # An ordinary commit only shows content that was edited some time before.
        timing = EXACT if len(parents.split()) > 1 else CONFIRM
        when = utc_from_epoch(int(ts))
        text = git(["show", f"{commit}:{rel}"], repo)
        src = f"git {repo.name}@{commit[:10]}{label}"
        if text is None:
            out.append(Observation(str(path), when, kind, timing, absent=True, source=src))
        else:
            out.append(Observation(str(path), when, kind, timing, sha=store.put(text), source=src))
    return out


def disk_observations(path: Path, has_history: bool, store: ContentStore) -> list[Observation]:
    if path.is_file():
        st = path.stat()
        text = path.read_text(encoding="utf-8", errors="replace")
        return [Observation(str(path), utc_from_epoch(st.st_mtime), "disk", EXACT, sha=store.put(text), source="on disk (mtime)")]
    if has_history and path.parent.is_dir():
        # Deleted at some point before the folder last changed.
        return [Observation(str(path), utc_from_epoch(path.parent.stat().st_mtime), "disk", CONFIRM, absent=True,
                            source="missing on disk (folder mtime)")]
    return []


# --------------------------------------------------------------------------- timelines


@dataclasses.dataclass
class Segment:
    start: datetime | None  # None: from the beginning of time
    state: str  # "content", "absent" or "unknown"
    sha: str | None
    confidence: str  # "exact" or "uncertain"
    source: str
    alternative: str | None = None  # in an uncertain gap, the content seen at its end


class Timeline:
    """What one definition file contained over time."""

    def __init__(self, path: str, observations: Iterable[Observation], store: ContentStore):
        self.path = path
        self.store = store
        obs = sorted(observations, key=lambda o: o.time)
        self.observations = obs
        self.segments: list[Segment] = [Segment(None, "unknown", None, "uncertain", "before any record")]
        self._build(obs)
        self._starts = [s.start for s in self.segments[1:]]

    def _open(self, when, state, sha, confidence, source, alternative=None):
        last = self.segments[-1]
        if last.start == when:
            self.segments.pop()
        self.segments.append(Segment(when, state, sha, confidence, source, alternative))

    def _build(self, obs: list[Observation]) -> None:
        store = self.store
        state, sha = "unknown", None
        confirmed_at: datetime | None = None  # last moment the current state was seen
        text: str | None = None
        for o in obs:
            if o.kind == "edit":
                if state == "content" and text is not None and o.old is not None and o.new is not None and (
                    text.count(o.old) == 1 or (o.replace_all and o.old in text)
                ):
                    text = text.replace(o.old, o.new) if o.replace_all else text.replace(o.old, o.new, 1)
                    sha = store.put(text)
                    text = normalise(text)
                    confirmed_at = o.time
                    self._open(o.time, "content", sha, "exact", f"edit replayed ({o.source})")
                    continue
                if state != "unknown" and confirmed_at is not None:
                    # The text the edit expected was not there: an unseen change.
                    self._mark_gap(confirmed_at, o.time, None)
                state, sha, text, confirmed_at = "unknown", None, None, None
                self._open(o.time, "unknown", None, "uncertain", f"edit on unknown content ({o.source})")
                continue

            new_state = "absent" if o.absent else "content"
            same = (new_state == state) and (o.sha == sha)
            if same:
                confirmed_at = o.time
                continue
            if o.timing == CONFIRM and state != "unknown" and confirmed_at is not None:
                # Changed somewhere between the last sighting and now.
                self._mark_gap(confirmed_at, o.time, o.sha)
            state, sha = new_state, o.sha
            text = store.get(sha) if sha else None
            confirmed_at = o.time
            self._open(o.time, new_state, sha, "exact", f"{o.kind}: {o.source}")

    def _mark_gap(self, since: datetime, until: datetime, alternative: str | None) -> None:
        current = self.segments[-1]
        if until <= since:
            return
        if current.start is not None and current.start >= since:
            current.confidence, current.alternative = "uncertain", alternative
            return
        self._open(since, current.state, current.sha, "uncertain",
                   f"changed unseen before {until.isoformat(timespec='seconds')}", alternative)

    def at(self, when: datetime) -> Segment:
        i = bisect.bisect_right(self._starts, when)
        return self.segments[i]

    @property
    def has_records(self) -> bool:
        return bool(self.observations)


# --------------------------------------------------------------------------- plugin versions


@dataclasses.dataclass
class PluginCommit:
    commit: str
    committed: datetime
    available: datetime  # first moment this version could have been on this machine
    evidence: str  # "cache folder", "install record" or "commit time"
    shas: dict[str, str | None]  # agent -> content sha (None: no such agent)
    version: str = ""  # Claude Code's version for this commit: the manifest's, or the commit's 12-digit prefix
    published: bool = True  # False: a later commit that kept an earlier commit's version string


class PluginHistory:
    """Which commit of this plugin a session most likely loaded.

    Plugins load at session start from the install cache, one folder per
    version (``cache/<marketplace>/<plugin>/<version>``).  Claude Code takes
    the version from ``plugin.json``, then the marketplace entry, and failing
    both uses the commit's first 12 hex digits, so a versionless plugin gets a
    new version with every commit.  Once a version is set, installed copies
    update only when the string changes: the commit that introduced it is the
    one that was published, unless an install record names the exact commit
    (``gitCommitSha``).  Later commits that kept the string were never loaded
    by an update, but a fresh install could have picked one up, so they still
    count as doubt.  A folder's creation time is when that version arrived;
    for versions whose folder is gone, the commit time is the earliest it
    could have arrived.
    """

    def __init__(self, commits: list[PluginCommit]):
        self.commits = sorted(commits, key=lambda c: c.committed)

    @classmethod
    def load(cls, repo: Path, store: ContentStore, plugins_dir: Path = HOME / ".claude" / "plugins",
             marketplace: str = "panda01", plugin: str = "panda01-agents") -> "PluginHistory":
        """Date every published commit of the plugin repository (read-only git)."""
        cache_root = plugins_dir / "cache" / marketplace / plugin
        installs = _install_records(plugins_dir / "installed_plugins.json", f"{plugin}@{marketplace}")
        # Installs come from the published branch, so read the upstream of the
        # current branch when there is one (unpushed commits were never installed).
        upstream = git(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"], repo)
        ref = upstream.strip() if upstream else "HEAD"
        log = git(["log", "--first-parent", "--format=%H%x09%ct", ref], repo) or ""
        groups: dict[str, list[tuple[str, datetime]]] = {}  # version -> its commits, oldest first
        for line in reversed(log.splitlines()):
            commit, ts = line.split("\t")
            groups.setdefault(plugin_version(repo, commit, plugin), []).append((commit, utc_from_epoch(int(ts))))
        commits: list[PluginCommit] = []
        for version, members in groups.items():
            record = installs.get(version)
            pinned = {c for c, _ in members if record and c in record.commits}
            # Without an install record naming the commit, the version reached
            # users from the commit that introduced it.
            published = pinned or {members[0][0]}
            for commit, committed in members:
                available, evidence = committed, "commit time"
                folder = cache_root / version
                if commit in published and folder.is_dir():
                    st = folder.stat()
                    born = getattr(st, "st_birthtime", None) or st.st_mtime
                    available, evidence = max(committed, utc_from_epoch(born)), "cache folder"
                elif commit in published and record:
                    available, evidence = max(committed, record.installed), "install record"
                shas = {}
                for agent in AGENTS:
                    text = git(["show", f"{commit}:agents/{agent}.md"], repo)
                    shas[agent] = store.put(text) if text is not None else None
                commits.append(PluginCommit(commit, committed, available, evidence, shas,
                                            version, commit in published))
        return cls(commits)

    def attribute(self, agent: str, session_start: datetime, run_start: datetime):
        """Return (sha, commit, confidence, note)."""
        # The run itself proves the loaded version defined this agent.
        defines = [c for c in self.commits if c.shas[agent] is not None]
        loaded = [c for c in defines if c.published and c.available <= session_start]
        if not loaded:
            # The session predates every version we can date that has this
            # agent, so the dating is off; the earliest such version is the
            # least-wrong guess.
            if not defines:
                return None, None, "uncertain", f"no published commit defines {agent}"
            first = min(defines, key=lambda c: c.committed)
            return first.shas[agent], first.commit, "uncertain", \
                f"session began before any dated version with {agent}; earliest is {first.commit[:12]}"
        active = max(loaded, key=lambda c: (c.available, c.committed))
        # Newer versions that a /reload-plugins or a missed update could have loaded,
        # commits that kept a version string (a fresh install could have got one),
        # and, when the active one is only dated by its commit, the one before it.
        plausible = [c for c in defines if active.committed < c.committed <= run_start]
        if active.evidence == "commit time":
            older = [c for c in loaded if c.committed < active.committed]
            if older:
                plausible.append(max(older, key=lambda c: c.committed))
        differing = {c.shas[agent] for c in plausible} - {active.shas[agent]}
        confidence = "exact" if not differing else "inferred"
        label = active.commit[:12] if active.version == active.commit[:12] else f"{active.version} at {active.commit[:12]}"
        note = f"plugin {label} ({active.evidence})"
        if differing:
            note += f"; could also be {', '.join(sorted(s or 'none' for s in differing))}"
        return active.shas[agent], active.commit, confidence, note


def plugin_version(repo: Path, commit: str, plugin: str) -> str:
    """The version Claude Code computes for the plugin at ``commit``.

    ``plugin.json`` comes first, then the plugin's entry in ``marketplace.json``;
    with neither, the commit's first 12 hex digits.
    """
    manifest = _json_at(repo, commit, ".claude-plugin/plugin.json")
    if isinstance(manifest, dict) and isinstance(manifest.get("version"), str) and manifest["version"]:
        return manifest["version"]
    market = _json_at(repo, commit, ".claude-plugin/marketplace.json")
    entries = market.get("plugins", []) if isinstance(market, dict) else []
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, dict) and entry.get("name") == plugin \
                and isinstance(entry.get("version"), str) and entry["version"]:
            return entry["version"]
    return commit[:12]


def _json_at(repo: Path, commit: str, path: str):
    text = git(["show", f"{commit}:{path}"], repo)
    if text is None:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


@dataclasses.dataclass
class InstallRecord:
    installed: datetime  # earliest install of this version on this machine
    commits: set[str]  # full commit hashes the installs name (gitCommitSha)


def _install_records(path: Path, key: str) -> dict[str, InstallRecord]:
    """Install records by version.  A versionless install records the commit's
    12-digit prefix as its version; a pinned one, the manifest's string."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    out: dict[str, InstallRecord] = {}
    for entry in (data.get("plugins") or data).get(key, []) or []:
        version = entry.get("version") or ""
        when = parse_time(entry.get("installedAt"))
        if not version or not when:
            continue
        record = out.setdefault(version, InstallRecord(when, set()))
        record.installed = min(record.installed, when)
        if entry.get("gitCommitSha"):
            record.commits.add(entry["gitCommitSha"])
    return out


# --------------------------------------------------------------------------- local resolution


class History:
    """Version timelines for every local definition file a run could have used."""

    def __init__(self, projects_dir: Path, file_history: Path, store: ContentStore,
                 user_agents: Path = HOME / ".claude" / "agents",
                 index_cache: Path = CACHE_DIR / "scan-index.json"):
        self.store = store
        self.user_agents = user_agents
        self.by_path: dict[str, list[Observation]] = {}
        for o in TranscriptIndex(projects_dir, store, file_history, index_cache).load():
            self.by_path.setdefault(o.path, []).append(o)
        self._timelines: dict[tuple[str, str | None], Timeline] = {}

    def timeline(self, path: Path, branch: str | None) -> Timeline:
        key = (str(path), branch)
        if key not in self._timelines:
            recorded = list(self.by_path.get(str(path), []))
            gitobs = git_observations(path, branch, self.store)
            disk = disk_observations(path, bool(recorded or gitobs), self.store)
            self._timelines[key] = Timeline(str(path), recorded + gitobs + disk, self.store)
        return self._timelines[key]

    def first_seen(self) -> dict[str, tuple[datetime, str]]:
        """Earliest moment each content was on disk, over the files looked at so far."""
        out: dict[str, tuple[datetime, str]] = {}
        for tl in self._timelines.values():
            for seg in tl.segments:
                if seg.sha and seg.start and (seg.sha not in out or seg.start < out[seg.sha][0]):
                    out[seg.sha] = (seg.start, f"{tl.path} ({seg.source})")
        return out

    def candidates(self, agent: str, cwd: str | None) -> list[Path]:
        """Definition files in the order Claude Code looks for them, closest first."""
        out: list[Path] = []
        if cwd:
            here = Path(cwd)
            top, _ = worktree_top(here)
            stop = top or here
            for d in [here, *here.parents]:
                out.append(d / ".claude" / "agents" / f"{agent}.md")
                if d == stop or d == HOME:
                    break
        user = self.user_agents / f"{agent}.md"
        if user not in out:
            out.append(user)
        return out

    def attribute(self, agent: str, cwd: str | None, branch: str | None, when: datetime):
        """Return (sha, path, confidence, note) for a local run starting at ``when``."""
        doubt: list[str] = []
        for path in self.candidates(agent, cwd):
            tl = self.timeline(path, branch)
            if not tl.has_records:
                continue  # never seen anywhere: treat as not there
            seg = tl.at(when)
            if seg.state == "absent":
                if seg.confidence != "exact":
                    doubt.append(f"{path} may have existed")
                continue
            if seg.state == "unknown":
                doubt.append(f"{path}: content unknown at this time")
                continue
            inferred = seg.source.startswith("git-inferred")
            confidence = "uncertain" if (doubt or seg.confidence != "exact") else ("inferred" if inferred else "exact")
            note = seg.source + (f"; {'; '.join(doubt)}" if doubt else "")
            if seg.alternative:
                note += f"; or {seg.alternative}"
            return seg.sha, str(path), confidence, note
        return None, None, "uncertain", "; ".join(doubt) or "no definition file found"
