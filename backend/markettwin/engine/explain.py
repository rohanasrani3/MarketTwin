"""Explains what an edit changed, in plain sentences, without an LLM."""

from ..contracts import KEY_NAMES, Case, Decision, Edits


def _money(currency: str, x: float) -> str:
    return f"{'-' if x < 0 else ''}{currency}{abs(x):,.0f}"


def explain(case: Case, before: Decision, after: Decision, edits: Edits) -> list[str]:
    cur = case.scenario.currency
    lines = []
    if before.status != after.status:
        lines.append(f"The recommendation changed from {before.status} to {after.status}.")
    elif edits.prices or edits.removed_evidence:
        lines.append(f"The recommendation is still {after.status}.")
    if before.market != after.market:
        lines.append(f"The strongest market is now {after.market}, not {before.market}.")

    old = {m.market: m for m in before.markets}
    for m in after.markets:
        prev = old[m.market]
        if m.price != prev.price:
            lines.append(
                f"{m.market}: at {_money(cur, m.price)} a month the expected return is "
                f"{_money(cur, m.base_return)}, compared with {_money(cur, prev.base_return)} "
                f"at {_money(cur, prev.price)}."
            )
        for a, b in zip(prev.assumptions, m.assumptions, strict=True):
            name = KEY_NAMES[a.key]
            if a.support != b.support:
                lines.append(f"{m.market}: {name} went from {a.support} to {b.support}.")
            if b.critical and not a.critical:
                lines.append(f"{m.market}: {name} alone can now reverse the outcome.")
            elif a.critical and not b.critical:
                lines.append(f"{m.market}: {name} alone can no longer reverse the outcome.")

    if after.money_at_risk > 0:
        lines.append(
            f"If one assumption turns out badly, launching now could lose "
            f"{_money(cur, after.money_at_risk)}."
        )
    if after.next_experiment:
        e = after.next_experiment
        lines.append(
            f"Next: {e.experiment.name} ({_money(cur, e.experiment.cost)}, "
            f"{e.experiment.days} days). Go ahead only if {KEY_NAMES[e.experiment.key]} "
            f"is {e.pass_if} {e.flip_value:,.1f}."
        )
    return lines
