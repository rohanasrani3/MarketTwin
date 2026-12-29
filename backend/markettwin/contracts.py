"""Shared data formats. Every part of MarketTwin talks through these.

Change them only with the team's agreement: the frontend mirrors them in lib/types.ts.
All money is in the scenario's currency.
"""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Key(StrEnum):
    """The five assumptions the engine needs for every market."""

    VARIABLE_COST = "variable_cost"  # cost to serve one customer for one month
    CAC = "cac"  # cost to acquire one customer at the reference price
    LIFETIME_MONTHS = "lifetime_months"  # how long a customer keeps paying
    FIXED_COST = "fixed_cost"  # setup, licences and compliance, paid from the budget
    PRICE_SENSITIVITY = "price_sensitivity"  # how fast CAC rises when price goes up


KEY_NAMES = {
    Key.VARIABLE_COST: "monthly cost to serve a customer",
    Key.CAC: "cost to win a customer",
    Key.LIFETIME_MONTHS: "months a customer stays",
    Key.FIXED_COST: "setup and compliance cost",
    Key.PRICE_SENSITIVITY: "price sensitivity",
}


class Status(StrEnum):
    PROCEED = "Proceed"
    TEST_FIRST = "Test First"
    DONT_PROCEED = "Don't Proceed"


class Support(StrEnum):
    VERIFIED = "verified"  # at least one direct source
    PARTIAL = "partial"  # proxy sources only
    UNVERIFIED = "unverified"  # nothing behind it


Kind = Literal["direct", "proxy"]


class Market(Strict):
    name: str
    price: float = Field(gt=0, description="Planned monthly price")
    reference_price: float = Field(gt=0, description="Price at which the CAC was estimated")


class Scenario(Strict):
    id: str = Field(pattern=r"^[a-z0-9-]+$")
    name: str
    product: str
    customer: str
    currency: str
    budget: float = Field(gt=0)
    markets: list[Market] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_markets(self):
        if len({m.name for m in self.markets}) < len(self.markets):
            raise ValueError("each market needs a different name")
        return self


class Evidence(Strict):
    id: str
    market: str
    claim: str
    source: str
    url: str | None = None
    kind: Kind | None = Field(default=None, description="None until an agent has judged it")
    synthetic: bool = Field(description="True when invented for a test scenario")


class Finding(Strict):
    """The researcher's link between one piece of evidence and one assumption."""

    evidence_id: str
    market: str
    key: Key
    note: str


class Assumption(Strict):
    market: str
    key: Key
    low: float = Field(ge=0)
    base: float = Field(ge=0)
    high: float = Field(ge=0)
    evidence_ids: list[str] = []
    rationale: str

    @model_validator(mode="after")
    def ordered(self):
        if not self.low <= self.base <= self.high:
            raise ValueError("needs low <= base <= high")
        if self.key in (Key.CAC, Key.LIFETIME_MONTHS) and self.low <= 0:
            raise ValueError(f"{self.key} must be above zero")
        return self


class Challenge(Strict):
    market: str
    key: Key
    issue: str
    needs_revision: bool = False


class Experiment(Strict):
    id: str
    market: str
    key: Key
    name: str
    method: str
    cost: float = Field(gt=0)
    days: int = Field(gt=0)
    reliability: float = Field(gt=0, le=1, description="Chance the test gives a clear answer")


class Step(Strict):
    role: str
    input_tokens: int = 0
    output_tokens: int = 0
    attempts: int = 1
    provider_faults: list[str] = []  # timeouts and the like that were retried


class Case(Strict):
    """Everything the agents produced. Saved to disk, so demos need no LLM."""

    scenario: Scenario
    evidence: list[Evidence]
    findings: list[Finding]
    assumptions: list[Assumption]
    challenges: list[Challenge]
    experiments: list[Experiment]
    steps: list[Step]
    model: str


# --- Engine output ---


class Edits(Strict):
    """What a user changes in the dashboard."""

    prices: dict[str, float] = {}
    removed_evidence: list[str] = []


class AssumptionResult(Strict):
    key: Key
    support: Support
    low: float
    base: float
    high: float
    flip_value: float | None  # value at which the business stops (or starts) making money
    flip_chance: float
    return_at_worst: float
    critical: bool


class RankedExperiment(Strict):
    experiment: Experiment
    flip_value: float
    pass_if: Literal["above", "below"]
    money_at_stake: float
    value_per_cost: float


class MarketResult(Strict):
    market: str
    price: float
    status: Status
    reason: str
    base_return: float
    best_return: float
    customers: float
    payback_months: float | None
    assumptions: list[AssumptionResult]
    experiments: list[RankedExperiment]


class Decision(Strict):
    status: Status
    market: str
    reason: str
    money_at_risk: float  # worst loss if any one assumption turns out badly
    next_experiment: RankedExperiment | None
    markets: list[MarketResult]
