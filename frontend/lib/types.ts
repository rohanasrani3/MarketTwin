// Mirrors backend/markettwin/contracts.py. Change both together.

export type Status = "Proceed" | "Test First" | "Don't Proceed";
export type Support = "verified" | "partial" | "unverified";

export interface Evidence {
  id: string;
  market: string;
  claim: string;
  source: string;
  url: string | null;
  kind: "direct" | "proxy" | null;
  synthetic: boolean;
}

export interface Case {
  scenario: {
    id: string;
    name: string;
    product: string;
    customer: string;
    currency: string;
    budget: number;
    markets: { name: string; price: number; reference_price: number }[];
  };
  evidence: Evidence[];
  assumptions: { market: string; key: string; evidence_ids: string[]; rationale: string }[];
  challenges: { market: string; key: string; issue: string; needs_revision: boolean }[];
  model: string;
}

export interface Launch {
  name: string;
  product: string;
  customer: string;
  currency: string;
  budget: number;
  markets: { name: string; price: number }[];
  facts: string[];
}

export interface Overview {
  live: boolean;
  launches: { id: string; name: string }[];
}

export interface Job {
  id: number;
  state: "running" | "done" | "failed";
  step: string;
  case_id: string | null;
  error: string | null;
}

export interface RankedExperiment {
  experiment: {
    id: string;
    market: string;
    key: string;
    name: string;
    method: string;
    cost: number;
    days: number;
    reliability: number;
  };
  flip_value: number;
  pass_if: "above" | "below";
  money_at_stake: number;
  value_per_cost: number;
}

export interface MarketResult {
  market: string;
  price: number;
  status: Status;
  reason: string;
  base_return: number;
  best_return: number;
  customers: number;
  payback_months: number | null;
  assumptions: {
    key: string;
    support: Support;
    low: number;
    base: number;
    high: number;
    flip_value: number | null;
    flip_chance: number;
    return_at_worst: number;
    critical: boolean;
  }[];
  experiments: RankedExperiment[];
}

export interface Decision {
  status: Status;
  market: string;
  reason: string;
  money_at_risk: number;
  next_experiment: RankedExperiment | null;
  markets: MarketResult[];
}
