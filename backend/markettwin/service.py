"""Ties settings, agents and storage together. Used by the API, the CLI and the comparison test."""

import re
import secrets
from collections.abc import Callable

from .agents.fake import FakeLLM
from .agents.llm import LLM, LLMError, OpenAICompatible
from .agents.pipeline import analyse
from .config import Settings
from .contracts import Case, Evidence, Market, Scenario
from .evidence.store import ScenarioFile, load_case, load_scenario, save_case, scenario_ids

OWN = "my-"  # launches people enter themselves. Git ignores cases/my-*.json.
OnStep = Callable[[str], None]


def make_llm(settings: Settings, file: ScenarioFile) -> LLM:
    return FakeLLM(file) if settings.llm_mode == "fake" else OpenAICompatible(settings)


def run(settings: Settings, name: str, on_step: OnStep | None = None) -> Case:
    if name.startswith(OWN):
        old = load_case(settings.cases_dir, name)
        evidence = [e.model_copy(update={"kind": None}) for e in old.evidence]
        return run_launch(settings, old.scenario, evidence, on_step)
    file = load_scenario(settings.scenarios_dir, name)
    llm = make_llm(settings, file)
    case = analyse(file.scenario, file.evidence, llm, settings.llm_token_budget, on_step)
    if settings.llm_mode == "live":
        save_case(settings.cases_dir, case)
    return case


def run_launch(
    settings: Settings, scenario: Scenario, evidence: list[Evidence], on_step: OnStep | None = None
) -> Case:
    """Analyse a launch somebody typed in. There is no reference answer, so this needs a model."""
    if settings.llm_mode != "live":
        raise LLMError("Analysing your own launch needs MT_LLM_MODE=live.")
    llm = OpenAICompatible(settings)
    case = analyse(scenario, evidence, llm, settings.llm_token_budget, on_step)
    save_case(settings.cases_dir, case)
    return case


def build_launch(
    name: str,
    product: str,
    customer: str,
    currency: str,
    budget: float,
    prices: dict[str, float],
    facts: list[str],
) -> tuple[Scenario, list[Evidence]]:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:30].strip("-")
    scenario = Scenario(
        id=OWN + "-".join(filter(None, [slug, secrets.token_hex(3)])),
        name=name,
        product=product,
        customer=customer,
        currency=currency,
        budget=budget,
        markets=[Market(name=m, price=p, reference_price=p) for m, p in prices.items()],
    )
    evidence = [
        Evidence(
            id=f"fact-{i}",
            market="Any",
            claim=fact,
            source="Entered by the founder",
            synthetic=False,
        )
        for i, fact in enumerate(facts, 1)
    ]
    return scenario, evidence


def all_ids(settings: Settings) -> list[str]:
    """Samples first, then launches people entered."""
    own = [i for i in scenario_ids(settings.cases_dir) if i.startswith(OWN)]
    return scenario_ids(settings.scenarios_dir) + own


def saved_or_fake(settings: Settings, name: str) -> Case:
    """A saved real run if there is one, otherwise the reference answer. Never calls a provider."""
    try:
        return load_case(settings.cases_dir, name)
    except KeyError:
        file = load_scenario(settings.scenarios_dir, name)
        return analyse(file.scenario, file.evidence, FakeLLM(file), settings.llm_token_budget)
