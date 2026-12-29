"""Does the three-agent setup beat one AI? Same evidence, rules and token budget for all three.

  one-ai          one model, no engine, with a self-review
  one-ai+engine   one model, with a self-review, and the engine decides
  three-agents    the MarketTwin pipeline

Run from backend/:  python -m markettwin.evals.compare --runs 3
"""

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from statistics import mean

from pydantic import Field

from ..agents.fake import FakeLLM
from ..agents.llm import LLM, LLMError, OpenAICompatible, Session
from ..agents.pipeline import analyse, check_assumptions, check_experiments, dump
from ..agents.prompts import DATA_RULE, MODEL
from ..config import ROOT, Settings
from ..contracts import Assumption, Case, Decision, Experiment, Key, Status, Step, Strict
from ..engine.decide import MAX_TEST_SHARE, decide
from ..evidence.store import ScenarioFile, load_scenario, scenario_ids

ARMS = ("one-ai", "one-ai+engine", "three-agents")
FLIP_TOLERANCE = 0.25
WORKERS = 6

RULES = f"""How to decide, for each market:
- An assumption's range is widened by its support. With direct evidence, use the plausible range.
  With proxy evidence only, widen it to at least 0.7 to 1.3 times the base. With no evidence, widen
  it to at least 0.4 to 1.8 times the base; also let lifetime_months fall to 1, and let
  price_sensitivity run from 0.2 to 2.5.
- An assumption is critical if moving it alone across its range, with the others at base, changes
  whether the return is above zero. The value where that happens is its flip value.
- Don't Proceed: a loss even with every assumption at its best; or a loss at base with nothing
  critical; or something is critical but no test under {MAX_TEST_SHARE:.0%} of the budget
  settles it.
- Proceed: a profit at base with nothing critical.
- Test First: anything else.
Recommend the best market: Proceed beats Test First, which beats Don't Proceed, then highest return.
Pick the test with the highest chance of reversing the outcome x money at stake x reliability
/ cost."""


class Sheet(Strict):
    """The answer every setup is scored on."""

    status: Status
    market: str
    critical_assumption: Key | None = Field(description="What to test first. Null if nothing")
    flip_value: float | None
    test_cost: float | None


class Combined(Strict):
    assumptions: list[Assumption]
    experiments: list[Experiment]


SINGLE = f"""You are an expert startup adviser. Stress-test this launch and make a recommendation.

{MODEL}

{RULES}

{DATA_RULE}"""

COMBINED = f"""You are an expert startup adviser. Stress-test this launch.
Give low, base and high estimates for each of the five assumptions in each market. Low and high are
the plausible extremes. Put an id in evidence_ids only if that evidence supports the number itself.
Watch for biased, outdated or contradictory sources. Then propose the cheapest clear experiment for
every assumption in every market. Reliability is the chance that the test settles the question.
A separate engine calculates returns and makes the decision.

{MODEL}

{DATA_RULE}"""

REVIEW = (
    "\n\nThis is your own draft. Look hard for mistakes, then give your corrected final answer."
)


def sheet_from(d: Decision) -> Sheet:
    n = d.next_experiment
    return Sheet(
        status=d.status,
        market=d.market,
        critical_assumption=n.experiment.key if n else None,
        flip_value=n.flip_value if n else None,
        test_cost=n.experiment.cost if n else None,
    )


def _case(file: ScenarioFile, assumptions, experiments, session: Session | None, model: str):
    return Case(
        scenario=file.scenario,
        evidence=file.evidence,
        findings=[],
        assumptions=assumptions,
        challenges=[],
        experiments=experiments,
        steps=session.steps if session else [],
        model=model,
    )


def reference_decision(file: ScenarioFile) -> Decision:
    ref = file.reference
    return decide(_case(file, ref.assumptions, ref.experiments, None, "reference"))


class FakeCompareLLM(FakeLLM):
    """Answers every setup from the reference. Only proves the plumbing works."""

    def __init__(self, file: ScenarioFile):
        super().__init__(file)
        sheet = sheet_from(reference_decision(file)).model_dump(mode="json")
        combined = {
            "assumptions": dump(file.reference.assumptions),
            "experiments": dump(file.reference.experiments),
        }
        self._answers |= {
            "one-ai": sheet,
            "one-ai-review": sheet,
            "combined": combined,
            "combined-review": combined,
        }


def answer(arm: str, file: ScenarioFile, llm: LLM, budget: int) -> tuple[Sheet, list[Step]]:
    s, ev = file.scenario, file.evidence
    if arm == "three-agents":
        case = analyse(s, ev, llm, budget)
        return sheet_from(decide(case)), case.steps

    session = Session(llm, budget)
    brief = {"scenario": s.model_dump(mode="json"), "evidence": dump(ev)}
    if arm == "one-ai":
        names = {m.name for m in s.markets}

        def check_sheet(x: Sheet) -> list[str]:
            return [] if x.market in names else [f"market must be one of {sorted(names)}"]

        draft = session.ask("one-ai", SINGLE, brief, Sheet, check_sheet)
        final = session.ask(
            "one-ai-review",
            SINGLE + REVIEW,
            {**brief, "draft": draft.model_dump(mode="json")},
            Sheet,
            check_sheet,
        )
        return final, session.steps

    def check_combined(x: Combined) -> list[str]:
        return check_assumptions(x.assumptions, s, ev) + check_experiments(x.experiments, s)

    draft = session.ask("combined", COMBINED, brief, Combined, check_combined)
    final = session.ask(
        "combined-review",
        COMBINED + REVIEW,
        {**brief, "draft": draft.model_dump(mode="json")},
        Combined,
        check_combined,
    )
    case = _case(file, final.assumptions, final.experiments, session, llm.model)
    return sheet_from(decide(case)), session.steps


def score(x: Sheet, file: ScenarioFile) -> dict[str, bool]:
    """Checks that do not apply to a scenario are left out rather than given away."""
    want = file.expected
    checks = {"status": x.status == want.status}
    if want.market and len(file.scenario.markets) > 1:
        checks["market"] = x.market == want.market
    if not want.critical:
        checks["assumption"] = x.critical_assumption is None
        return checks
    hit = x.critical_assumption in want.critical
    checks["assumption"] = hit
    truth = next(
        a.flip_value
        for m in reference_decision(file).markets
        if m.market == want.market
        for a in m.assumptions
        if a.key == want.critical[0]
    )
    checks["flip_value"] = (
        hit and x.flip_value is not None and abs(x.flip_value - truth) <= FLIP_TOLERANCE * truth
    )
    limit = MAX_TEST_SHARE * file.scenario.budget
    checks["test"] = hit and x.test_cost is not None and 0 < x.test_cost <= limit
    return checks


def _average(rows: list[dict], field: str, scenario: str | None = None) -> str:
    values = [r[field] for r in rows if scenario in (None, r["scenario"])]
    return f"{mean(values):.0%}" if values else "-"


def main() -> None:
    settings = Settings()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--scenario", choices=scenario_ids(settings.scenarios_dir))
    args = parser.parse_args()
    fake = settings.llm_mode == "fake"
    names = [args.scenario] if args.scenario else scenario_ids(settings.scenarios_dir)
    files = {n: load_scenario(settings.scenarios_dir, n) for n in names}
    shared = None if fake else OpenAICompatible(settings)

    def job(spec: tuple[int, str, str]) -> dict:
        run, name, arm = spec
        file, start = files[name], time.monotonic()
        row = {"run": run, "scenario": name, "setup": arm}
        try:
            llm = shared or FakeCompareLLM(file)
            sheet, steps = answer(arm, file, llm, settings.llm_token_budget)
            tokens = sum(x.input_tokens + x.output_tokens for x in steps)
            row |= {"checks": score(sheet, file), "tokens": tokens}
            row["provider_faults"] = [f for x in steps for f in x.provider_faults]
            row["answer"] = sheet.model_dump(mode="json")
        except LLMError as e:
            # A provider fault says nothing about answer quality, so it gets no score.
            row |= {"checks": {}, "tokens": None, "error": str(e)}
        row["score"] = mean(row["checks"].values()) if row["checks"] else None
        row["seconds"] = round(time.monotonic() - start, 1)
        return row

    jobs = [(r, n, a) for r in range(args.runs) for n in names for a in ARMS]
    with ThreadPoolExecutor(WORKERS) as pool:
        rows = list(pool.map(job, jobs))

    if fake:
        print("FAKE MODE: every setup copies the reference answer. These are not results.\n")
    print("Score covers finished runs only. Failed runs are counted separately.")
    print(f"{'setup':<15}{'score':>7}{'finished':>10}{'tokens':>9}{'seconds':>9}  per scenario")
    for arm in ARMS:
        mine = [r for r in rows if r["setup"] == arm]
        done = [r for r in mine if r["score"] is not None]
        per = " ".join(f"{n}={_average(done, 'score', n)}" for n in names)
        finished = f"{len(done)}/{len(mine)}"
        tokens = f"{mean(r['tokens'] for r in done):,.0f}" if done else "-"
        seconds = f"{mean(r['seconds'] for r in done):.1f}" if done else "-"
        score_all = _average(done, "score")
        print(f"{arm:<15}{score_all:>7}{finished:>10}{tokens:>9}{seconds:>9}  {per}")
    for r in rows:
        if "error" in r:
            print(f"failed: {r['scenario']} / {r['setup']}: {r['error']}")
        for fault in r.get("provider_faults", []):
            print(f"retried: {r['scenario']} / {r['setup']}: {fault}")
    if not fake:
        folder = ROOT / "evals" / "results"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{datetime.now():%Y%m%d-%H%M%S}.json"
        path.write_text(
            json.dumps({"model": settings.llm_model, "rows": rows}, indent=2), encoding="utf-8"
        )
        print(f"\nSaved to {path}")


if __name__ == "__main__":
    main()
