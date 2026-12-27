"""Link planner runs to the runs that carried out their plans.

The planner writes its plan to ``<scratch>/plans/<date>-<slug>-details.md`` and
hands that path back; every implementer, simplify and manual-verifier run is
briefed with it.  So a plan is identified by its project and plan key (see
``runs.plan_keys``), and each run is linked to a plan:

    exact     the run's brief names that one plan
    inferred  the brief names several plans (the latest one begun before the
              run is chosen), or names none and its session holds plans of its
              project (the latest one begun before the run is chosen)
    unlinked  no plan could be found for the run

A planner run belongs to the plan it produced (``Run.wrote_plan``); a revision
planner edits the plan files of the plan it revises, so it joins that plan.
A plan's version is the version of the first planner run that wrote it.
"""

from __future__ import annotations

import dataclasses
from datetime import datetime
from pathlib import Path
from typing import Callable

from runs import Run

PLANNER = "planner"


@dataclasses.dataclass
class Link:
    run: Run
    confidence: str  # "exact" or "inferred"
    note: str


@dataclasses.dataclass
class Plan:
    project: str
    key: str
    planner_runs: list[Run] = dataclasses.field(default_factory=list)
    links: list[Link] = dataclasses.field(default_factory=list)

    @property
    def start(self) -> datetime:
        return min(r.start for r in self.planner_runs)

    @property
    def version(self) -> str:
        first = min(self.planner_runs, key=lambda r: r.start)
        return first.version or "unknown"

    @property
    def sessions(self) -> set[Path]:
        return {r.session_transcript for r in self.planner_runs}

    def runs_of(self, agent: str) -> list[Run]:
        if agent == PLANNER:
            return list(self.planner_runs)
        return [link.run for link in self.links if link.run.agent == agent]


@dataclasses.dataclass
class Linked:
    plans: list[Plan]
    unlinked: list[Run]  # non-planner runs with no plan
    planless: list[Run]  # planner runs that wrote no plan file


def link_plans(runs: list[Run], project_of: Callable[[str | None], str]) -> Linked:
    plans: dict[tuple[str, str], Plan] = {}
    planless: list[Run] = []
    for run in sorted((r for r in runs if r.agent == PLANNER), key=lambda r: r.start):
        if run.wrote_plan is None:
            planless.append(run)
            continue
        project = project_of(run.cwd)
        plans.setdefault((project, run.wrote_plan), Plan(project, run.wrote_plan)).planner_runs.append(run)

    by_session: dict[Path, list[Plan]] = {}
    for plan in plans.values():
        for session in plan.sessions:
            by_session.setdefault(session, []).append(plan)

    unlinked: list[Run] = []
    for run in sorted((r for r in runs if r.agent != PLANNER), key=lambda r: r.start):
        project = project_of(run.cwd)
        named = [plans[(project, k)] for k in run.brief_plans if (project, k) in plans]
        if len(named) == 1:
            named[0].links.append(Link(run, "exact", "brief names the plan"))
            continue
        if named:
            candidates, why = named, f"brief names {len(named)} plans"
        else:
            candidates = [p for p in by_session.get(run.session_transcript, []) if p.project == project]
            why = ("brief names a plan no planner run wrote" if run.brief_plans
                   else "brief names no plan") + f"; {len(candidates)} plan(s) in its session"
        chosen = latest_before(candidates, run.start)
        if chosen is None:
            unlinked.append(run)
        else:
            chosen.links.append(Link(run, "inferred", f"{why}, the latest one begun before the run"))
    ordered = sorted(plans.values(), key=lambda p: p.start)
    return Linked(ordered, unlinked, planless)


def latest_before(plans: list[Plan], when: datetime) -> Plan | None:
    earlier = [p for p in plans if p.start <= when]
    return max(earlier, key=lambda p: p.start) if earlier else None
