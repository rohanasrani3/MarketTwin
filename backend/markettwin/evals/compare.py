"""Does the three-agent setup beat one AI? Same evidence, rules and token budget for all three.

  one-ai          one model, no engine, with a self-review
  one-ai+engine   one model, with a self-review, and the engine decides
  three-agents    the MarketTwin pipeline

Run from backend/:  python -m markettwin.evals.compare --runs 3
"""

import argparse
import csv
import json
import random
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from statistics import mean

from pydantic import Field, ValidationError

from ..agents.fake import FakeLLM
from ..agents.llm import LLM, LLMError, OpenAICompatible, Session
from ..agents.pipeline import (
    analyse,
    check_assumptions,
    check_experiments,
    check_kinds,
    dump,
    with_kinds,
)
from ..agents.prompts import DATA_RULE, KIND_RULE, MODEL
from ..config import ROOT, Settings
from ..contracts import (
    KEY_NAMES,
    Assumption,
    Case,
    Decision,
    Experiment,
    Key,
    Kind,
    Status,
    Step,
    Strict,
)
from ..engine.decide import MAX_TEST_SHARE, decide
from ..evidence.store import Expected, ScenarioFile, load_scenario, scenario_ids

ARMS = ("one-ai", "one-ai+engine", "three-agents")
FLIP_TOLERANCE = 0.25
HARD = ROOT / "evals" / "hard"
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
    test_name: str | None
    test_method: str | None
    test_days: int | None


class Combined(Strict):
    evidence_kinds: dict[str, Kind] = {}
    assumptions: list[Assumption]
    experiments: list[Experiment]


SINGLE = f"""You are an expert startup adviser. Stress-test this launch and make a recommendation.
If some evidence has no kind, judge for yourself whether it is direct or proxy.

{MODEL}

{RULES}

{DATA_RULE}"""

COMBINED = f"""You are an expert startup adviser. Stress-test this launch.
Give low, base and high estimates for each of the five assumptions in each market. Low and high are
the plausible extremes. Put an id in evidence_ids only if that evidence supports the number itself.
Watch for biased, outdated or contradictory sources. {KIND_RULE}
Then propose the cheapest clear experiment for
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
        test_name=n.experiment.name if n else None,
        test_method=n.experiment.method if n else None,
        test_days=n.experiment.days if n else None,
    )


def _case(
    file: ScenarioFile, assumptions, experiments, session: Session | None, model: str, kinds=None
):
    return Case(
        scenario=file.scenario,
        evidence=with_kinds(file.evidence, kinds or {}),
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
        return (
            check_assumptions(x.assumptions, s, ev)
            + check_experiments(x.experiments, s)
            + check_kinds(x.evidence_kinds, ev)
        )

    draft = session.ask("combined", COMBINED, brief, Combined, check_combined)
    final = session.ask(
        "combined-review",
        COMBINED + REVIEW,
        {**brief, "draft": draft.model_dump(mode="json")},
        Combined,
        check_combined,
    )
    case = _case(
        file, final.assumptions, final.experiments, session, llm.model, final.evidence_kinds
    )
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
    span = None
    if want.flip_low is not None:
        span = (want.flip_low, want.flip_high)
    elif file.reference:
        truth = next(
            a.flip_value
            for m in reference_decision(file).markets
            if m.market == want.market
            for a in m.assumptions
            if a.key == want.critical[0]
        )
        span = (truth * (1 - FLIP_TOLERANCE), truth * (1 + FLIP_TOLERANCE))
    if span:
        checks["flip_value"] = (
            hit and x.flip_value is not None and span[0] <= x.flip_value <= span[1]
        )
    limit = MAX_TEST_SHARE * file.scenario.budget
    checks["test"] = hit and x.test_cost is not None and 0 < x.test_cost <= limit
    return checks


def read_key(path: Path, files: dict[str, ScenarioFile]) -> dict[str, Expected]:
    """Read the hand-written answer key. Rows without a status are skipped."""
    key = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        for line, row in enumerate(csv.DictReader(f), 2):
            row = {k: (v or "").strip() for k, v in row.items() if k}
            if not row["status"] or row["scenario"] not in files:
                continue
            try:
                expected = Expected(
                    status=row["status"].replace("\u2019", "'"),
                    market=row["market"] or None,
                    critical=[k.strip() for k in row["test_first"].split(";") if k.strip()],
                    flip_low=row["flip_low"] or None,
                    flip_high=row["flip_high"] or None,
                )
            except ValidationError as e:
                fields = ", ".join(str(x["loc"][0]) for x in e.errors())
                raise SystemExit(f"{path.name} line {line}: check {fields}") from None
            markets = {m.name for m in files[row["scenario"]].scenario.markets}
            if expected.market and expected.market not in markets:
                raise SystemExit(
                    f"{path.name} line {line}: market must be one of {sorted(markets)}"
                )
            if expected.status == Status.TEST_FIRST and not expected.critical:
                raise SystemExit(f"{path.name} line {line}: Test First needs a test_first value")
            if (expected.flip_low is None) != (expected.flip_high is None):
                raise SystemExit(f"{path.name} line {line}: fill in both flip values or neither")
            key[row["scenario"]] = expected
    return key


REVIEW_QUESTIONS = ("realistic_at_this_cost (yes/no)", "would_settle_the_question (yes/no)")


def _cell(value) -> str:
    """Stop Excel from running model output as a formula."""
    text = str(value if value is not None else "")
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def write_review(path: Path, rows: list[dict], files: dict[str, ScenarioFile]) -> int:
    """List the suggested tests in random order, without saying which setup wrote each one."""
    found = [r for r in rows if (r.get("answer") or {}).get("test_name")]
    if not found:
        return 0
    random.shuffle(found)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        out = csv.writer(f)
        out.writerow(
            ["id", "launch", "budget", "question", "test", "how", "cost", "days", *REVIEW_QUESTIONS]
        )
        for r in found:
            r["review_id"] = secrets.token_hex(3)
            s, a = files[r["scenario"]].scenario, r["answer"]
            question = f"{KEY_NAMES[a['critical_assumption']]} in {a['market']}"
            cells = [r["review_id"], s.name, f"{s.currency}{s.budget:,.0f}", question]
            cells += [a["test_name"], a["test_method"], a["test_cost"], a["test_days"], "", ""]
            out.writerow([_cell(c) for c in cells])
    return len(found)


def tally(review: Path) -> str:
    """Match a filled-in review sheet back to the setups."""
    results = review.with_name(review.name.replace("-review.csv", ".json"))
    rows = json.loads(results.read_text(encoding="utf-8"))["rows"]
    setup = {r["review_id"]: r["setup"] for r in rows if "review_id" in r}
    votes: dict[str, list[tuple[bool, ...]]] = {arm: [] for arm in ARMS}
    with review.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            marks = [row[q].strip().lower()[:1] for q in REVIEW_QUESTIONS]
            if all(m in ("y", "n") for m in marks):
                votes[setup[row["id"].lstrip("'")]].append(tuple(m == "y" for m in marks))
    lines = [f"{'setup':<15}{'reviewed':>9}{'realistic':>11}{'settles it':>12}{'both':>6}"]
    for arm, v in votes.items():
        realistic, settles, both = sum(a for a, _ in v), sum(b for _, b in v), sum(map(all, v))
        lines.append(f"{arm:<15}{len(v):>9}{realistic:>11}{settles:>12}{both:>6}")
    return "\n".join(lines)


def _average(rows: list[dict], field: str, scenario: str | None = None) -> str:
    values = [r[field] for r in rows if scenario in (None, r["scenario"])]
    return f"{mean(values):.0%}" if values else "-"


def show(rows: list[dict], names: list[str]) -> None:
    print("Score covers finished runs only. Failed runs are counted separately.")
    print(f"{'setup':<15}{'score':>7}{'finished':>10}{'tokens':>9}{'seconds':>9}  per scenario")
    for arm in ARMS:
        mine = [r for r in rows if r["setup"] == arm]
        done = [r for r in mine if "error" not in r]
        scored = [r for r in done if r["score"] is not None]
        per = " ".join(f"{n}={_average(scored, 'score', n)}" for n in names)
        finished = f"{len(done)}/{len(mine)}"
        tokens = f"{mean(r['tokens'] for r in done):,.0f}" if done else "-"
        seconds = f"{mean(r['seconds'] for r in done):.1f}" if done else "-"
        print(
            f"{arm:<15}{_average(scored, 'score'):>7}{finished:>10}{tokens:>9}{seconds:>9}  {per}"
        )
    for r in rows:
        if "error" in r:
            print(f"failed: {r['scenario']} / {r['setup']}: {r['error']}")
        for fault in r.get("provider_faults", []):
            print(f"retried: {r['scenario']} / {r['setup']}: {fault}")


def main() -> None:
    settings = Settings()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--scenario")
    parser.add_argument(
        "--hard", action="store_true", help="messy evidence, answer key by a person"
    )
    parser.add_argument("--tally", type=Path, metavar="REVIEW_CSV", help="count a finished review")
    args = parser.parse_args()
    if args.tally:
        print(tally(args.tally))
        return

    fake = settings.llm_mode == "fake"
    if args.hard and fake:
        parser.error("--hard has no fake answers. Set MT_LLM_MODE=live.")
    folder = HARD if args.hard else settings.scenarios_dir
    names = scenario_ids(folder)
    if args.scenario:
        if args.scenario not in names:
            parser.error(f"--scenario must be one of: {', '.join(names)}")
        names = [args.scenario]
    files = {n: load_scenario(folder, n) for n in names}
    if args.hard:
        key = read_key(HARD / "answer-key.csv", files)
        for n, file in files.items():
            file.expected = key.get(n)
        if blank := [n for n in names if n not in key]:
            print(f"No answer key yet for {', '.join(blank)}, so these get no score.\n")
    shared = None if fake else OpenAICompatible(settings)

    def job(spec: tuple[int, str, str]) -> dict:
        run, name, arm = spec
        file, start = files[name], time.monotonic()
        row = {"run": run, "scenario": name, "setup": arm}
        try:
            llm = shared or FakeCompareLLM(file)
            sheet, steps = answer(arm, file, llm, settings.llm_token_budget)
            row["checks"] = score(sheet, file) if file.expected else {}
            row["tokens"] = sum(x.input_tokens + x.output_tokens for x in steps)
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
    show(rows, names)
    if fake:
        return
    results = ROOT / "evals" / "results"
    results.mkdir(parents=True, exist_ok=True)
    path = results / f"{datetime.now():%Y%m%d-%H%M%S}.json"
    review = path.with_name(f"{path.stem}-review.csv")
    count = write_review(review, rows, files)
    path.write_text(
        json.dumps({"model": settings.llm_model, "rows": rows}, indent=2), encoding="utf-8"
    )
    print(f"\nSaved to {path}")
    if count:
        print(f"Blind review sheet: {review}")


if __name__ == "__main__":
    main()
