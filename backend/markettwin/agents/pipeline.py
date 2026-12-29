"""Researcher -> analyst -> engine -> reviewer, with at most one revision by the analyst."""

from collections.abc import Callable

from ..contracts import (
    Assumption,
    Case,
    Challenge,
    Evidence,
    Experiment,
    Finding,
    Key,
    Kind,
    Scenario,
    Strict,
)
from ..engine.decide import decide
from .llm import LLM, Session
from .prompts import ANALYST, RESEARCHER, REVIEWER


class Research(Strict):
    findings: list[Finding]
    evidence_kinds: dict[str, Kind] = {}


class Analysis(Strict):
    assumptions: list[Assumption]


class Review(Strict):
    challenges: list[Challenge]
    experiments: list[Experiment]


def slots(scenario: Scenario) -> set[tuple[str, Key]]:
    return {(m.name, k) for m in scenario.markets for k in Key}


def _label(slot: tuple[str, Key]) -> str:
    return f"{slot[0]}/{slot[1]}"


def check_kinds(kinds: dict[str, Kind], evidence: list[Evidence]) -> list[str]:
    want = {e.id for e in evidence if e.kind is None}
    return [f"evidence_kinds is missing {i}" for i in sorted(want - set(kinds))]


def with_kinds(evidence: list[Evidence], kinds: dict[str, Kind]) -> list[Evidence]:
    """Fill in only what was unlabelled. An agent cannot overrule a label we already have."""
    return [e if e.kind else e.model_copy(update={"kind": kinds[e.id]}) for e in evidence]


def check_research(r: Research, scenario: Scenario, evidence: list[Evidence]) -> list[str]:
    ids, valid = {e.id for e in evidence}, slots(scenario)
    return [
        f"unknown evidence id {f.evidence_id}" for f in r.findings if f.evidence_id not in ids
    ] + [f"unknown market {f.market}" for f in r.findings if (f.market, f.key) not in valid]


def check_assumptions(
    assumptions: list[Assumption], scenario: Scenario, evidence: list[Evidence]
) -> list[str]:
    ids = {e.id for e in evidence}
    got = [(a.market, a.key) for a in assumptions]
    want = slots(scenario)
    problems = [f"missing assumption {_label(s)}" for s in sorted(want - set(got))]
    problems += [f"unexpected assumption {_label(s)}" for s in sorted(set(got) - want)]
    problems += [f"duplicate assumption {_label(s)}" for s in sorted(set(got)) if got.count(s) > 1]
    for a in assumptions:
        problems += [f"unknown evidence id {i}" for i in a.evidence_ids if i not in ids]
    return problems


def check_experiments(experiments: list[Experiment], scenario: Scenario) -> list[str]:
    got = {(e.market, e.key) for e in experiments}
    want = slots(scenario)
    problems = [f"missing experiment for {_label(s)}" for s in sorted(want - got)]
    problems += [f"unexpected experiment for {_label(s)}" for s in sorted(got - want)]
    ids = [e.id for e in experiments]
    problems += [f"duplicate experiment id {i}" for i in sorted(set(ids)) if ids.count(i) > 1]
    return problems


def check_review(r: Review, scenario: Scenario) -> list[str]:
    valid = slots(scenario)
    return check_experiments(r.experiments, scenario) + [
        f"unknown market {c.market}" for c in r.challenges if (c.market, c.key) not in valid
    ]


def dump(items: list) -> list[dict]:
    return [i.model_dump(mode="json") for i in items]


def analyse(
    scenario: Scenario,
    evidence: list[Evidence],
    llm: LLM,
    token_budget: int,
    on_step: Callable[[str], None] | None = None,
) -> Case:
    session = Session(llm, token_budget, on_step)
    brief = {"scenario": scenario.model_dump(mode="json"), "evidence": dump(evidence)}

    research = session.ask(
        "researcher",
        RESEARCHER,
        brief,
        Research,
        lambda r: check_research(r, scenario, evidence) + check_kinds(r.evidence_kinds, evidence),
    )
    evidence = with_kinds(evidence, research.evidence_kinds)
    brief["evidence"] = dump(evidence)

    def ask_analyst(role: str, extra: dict) -> list[Assumption]:
        return session.ask(
            role,
            ANALYST,
            {**brief, "findings": dump(research.findings), **extra},
            Analysis,
            lambda a: check_assumptions(a.assumptions, scenario, evidence),
        ).assumptions

    case = Case(
        scenario=scenario,
        evidence=evidence,
        findings=research.findings,
        assumptions=ask_analyst("analyst", {}),
        challenges=[],
        experiments=[],
        steps=[],
        model=llm.model,
    )

    review = session.ask(
        "reviewer",
        REVIEWER,
        {
            **brief,
            "findings": dump(research.findings),
            "assumptions": dump(case.assumptions),
            "engine_results": [
                m.model_dump(mode="json", exclude={"experiments", "status", "reason"})
                for m in decide(case).markets
            ],
        },
        Review,
        lambda r: check_review(r, scenario),
    )
    case.challenges, case.experiments = review.challenges, review.experiments

    if to_revise := [c for c in review.challenges if c.needs_revision]:
        case.assumptions = ask_analyst(
            "analyst-revision",
            {"previous_assumptions": dump(case.assumptions), "challenges": dump(to_revise)},
        )
    case.steps = session.steps
    return case
