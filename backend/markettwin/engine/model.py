"""The arithmetic. No LLM is involved anywhere in this folder.

customers  = (budget - fixed_cost) / effective_cac
effective_cac = cac * (price / reference_price) ** price_sensitivity
return     = customers * (price - variable_cost) * lifetime_months - budget

Known limits: it is a one-budget launch model. It ignores word of mouth, later
reinvestment and the time value of money.
"""

from ..contracts import Key, Market

Values = dict[Key, float]


def customers(market: Market, budget: float, v: Values) -> float:
    ratio = market.price / market.reference_price
    cac = v[Key.CAC] * ratio ** v[Key.PRICE_SENSITIVITY]
    return max(0.0, budget - v[Key.FIXED_COST]) / cac


def net_return(market: Market, budget: float, v: Values) -> float:
    margin = market.price - v[Key.VARIABLE_COST]
    return customers(market, budget, v) * margin * v[Key.LIFETIME_MONTHS] - budget


def payback_months(market: Market, budget: float, v: Values) -> float | None:
    margin = market.price - v[Key.VARIABLE_COST]
    count = customers(market, budget, v)
    if margin <= 0 or count == 0:
        return None
    return (budget - v[Key.FIXED_COST]) / count / margin
