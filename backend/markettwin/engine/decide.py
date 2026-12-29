"""Turns assumptions into a decision, flip points and a ranked list of experiments."""

from ..contracts import (
    KEY_NAMES,
    Assumption,
    AssumptionResult,
    Case,
    Decision,
    Edits,
    Evidence,
    Experiment,
    Key,
    Market,
    MarketResult,
    RankedExperiment,
    Status,
    Support,
)
from .model import Values, customers, net_return, payback_months

# Weaker support means a wider range. Multipliers apply to the base value.
WIDEN = {
    Support.VERIFIED: (1.0, 1.0),
    Support.PARTIAL: (0.7, 1.3),
    Support.UNVERIFIED: (0.4, 1.8),
}
UNVERIFIED_SENSITIVITY = (0.2, 2.5)
MAX_TEST_SHARE = 0.3  # never recommend a test costing more than 30% of the budget
SEARCH_STEPS = 60


def support_for(a: Assumption, evidence: dict[str, Evidence]) -> Support:
    kinds = {evidence[i].kind for i in a.evidence_ids if i in evidence}
    if "direct" in kinds:
        return Support.VERIFIED
    return Support.PARTIAL if kinds else Support.UNVERIFIED


def effective_range(a: Assumption, support: Support) -> tuple[float, float]:
    low_x, high_x = WIDEN[support]
    low, high = min(a.low, a.base * low_x), max(a.high, a.base * high_x)
    if support is Support.UNVERIFIED:
        if a.key is Key.LIFETIME_MONTHS:
            low = min(low, 1.0)  # with no evidence, customers may cancel after a month
        if a.key is Key.PRICE_SENSITIVITY:
            low, high = min(low, UNVERIFIED_SENSITIVITY[0]), max(high, UNVERIFIED_SENSITIVITY[1])
    return low, high


def triangular_cdf(x: float, low: float, mode: float, high: float) -> float:
    if x <= low:
        return 0.0
    if x >= high:
        return 1.0
    if x <= mode:
        return (x - low) ** 2 / ((high - low) * (mode - low))
    return 1 - (high - x) ** 2 / ((high - low) * (high - mode))


def _crossing(f, low: float, high: float) -> float | None:
    """Where f changes sign between low and high. f is monotonic in every assumption."""
    positive = f(low) > 0
    if positive == (f(high) > 0):
        return None
    for _ in range(SEARCH_STEPS):
        mid = (low + high) / 2
        if (f(mid) > 0) == positive:
            low = mid
        else:
            high = mid
    return (low + high) / 2


def _assess(market: Market, budget: float, base: Values, a: Assumption, support: Support):
    low, high = effective_range(a, support)

    def f(x: float) -> float:
        return net_return(market, budget, {**base, a.key: x})

    flip = _crossing(f, low, high)
    chance = 0.0
    if flip is not None:
        below = triangular_cdf(flip, low, a.base, high)
        chance = below if a.base > flip else 1 - below
    return AssumptionResult(
        key=a.key,
        support=support,
        low=low,
        base=a.base,
        high=high,
        flip_value=flip,
        flip_chance=chance,
        return_at_worst=min(f(low), f(high)),
        critical=flip is not None,
    ), (low if f(low) > f(high) else high)


def _rank(
    market: Market,
    budget: float,
    base: Values,
    results: list[AssumptionResult],
    experiments: list[Experiment],
) -> list[RankedExperiment]:
    base_return = net_return(market, budget, base)
    by_key = {r.key: r for r in results if r.critical}
    ranked = []
    for e in experiments:
        r = by_key.get(e.key)
        if e.market != market.name or r is None or e.cost > budget * MAX_TEST_SHARE:
            continue
        ends = {x: net_return(market, budget, {**base, e.key: x}) for x in (r.low, r.high)}
        # Money saved by finding out it fails, or gained by finding out it works.
        stake = min(budget, -min(ends.values()) if base_return > 0 else max(ends.values()))
        ranked.append(
            RankedExperiment(
                experiment=e,
                flip_value=r.flip_value,
                pass_if="above" if ends[r.high] > ends[r.low] else "below",
                money_at_stake=stake,
                value_per_cost=r.flip_chance * stake * e.reliability / e.cost,
            )
        )
    return sorted(ranked, key=lambda x: x.value_per_cost, reverse=True)


def _names(results: list[AssumptionResult]) -> str:
    ordered = sorted(results, key=lambda r: r.flip_chance, reverse=True)
    return ", ".join(KEY_NAMES[r.key] for r in ordered)


def evaluate_market(case: Case, market: Market, evidence: dict[str, Evidence]) -> MarketResult:
    budget = case.scenario.budget
    assumptions = {a.key: a for a in case.assumptions if a.market == market.name}
    missing = set(Key) - set(assumptions)
    if missing:
        raise ValueError(f"{market.name} is missing assumptions: {sorted(missing)}")

    base = {k: a.base for k, a in assumptions.items()}
    results, best = [], {}
    for key in Key:
        a = assumptions[key]
        result, best[key] = _assess(market, budget, base, a, support_for(a, evidence))
        results.append(result)

    base_return = net_return(market, budget, base)
    best_return = net_return(market, budget, best)
    critical = [r for r in results if r.critical]
    ranked = _rank(market, budget, base, results, case.experiments)

    if best_return <= 0:
        status = Status.DONT_PROCEED
        reason = "Loses money even if every assumption turns out favourably."
    elif not critical and base_return > 0:
        status = Status.PROCEED
        reason = "Still makes money if any single assumption turns out badly."
    elif not critical:
        status = Status.DONT_PROCEED
        reason = "Loses money, and no single assumption could rescue it."
    elif not ranked:
        status = Status.DONT_PROCEED
        reason = f"The outcome depends on {_names(critical)}, and no affordable test settles it."
    else:
        status = Status.TEST_FIRST
        verb = "makes" if base_return > 0 else "loses"
        reason = (
            f"The base case {verb} money, but that could reverse depending on {_names(critical)}."
        )

    return MarketResult(
        market=market.name,
        price=market.price,
        status=status,
        reason=reason,
        base_return=base_return,
        best_return=best_return,
        customers=customers(market, budget, base),
        payback_months=payback_months(market, budget, base),
        assumptions=results,
        experiments=ranked if status is Status.TEST_FIRST else [],
    )


ORDER = {Status.PROCEED: 2, Status.TEST_FIRST: 1, Status.DONT_PROCEED: 0}


def decide(case: Case, edits: Edits | None = None) -> Decision:
    edits = edits or Edits()
    names = {m.name for m in case.scenario.markets}
    if unknown := set(edits.prices) - names:
        raise ValueError(f"unknown markets: {sorted(unknown)}")
    if any(p <= 0 for p in edits.prices.values()):
        raise ValueError("prices must be above zero")

    evidence = {e.id: e for e in case.evidence if e.id not in edits.removed_evidence}
    markets = [
        m.model_copy(update={"price": edits.prices.get(m.name, m.price)})
        for m in case.scenario.markets
    ]
    results = [evaluate_market(case, m, evidence) for m in markets]
    results.sort(key=lambda r: (ORDER[r.status], r.base_return), reverse=True)
    top = results[0]
    worst = min([top.base_return, *(r.return_at_worst for r in top.assumptions)])
    return Decision(
        status=top.status,
        market=top.market,
        reason=top.reason,
        money_at_risk=min(case.scenario.budget, max(0.0, -worst)),
        next_experiment=top.experiments[0] if top.experiments else None,
        markets=results,
    )
