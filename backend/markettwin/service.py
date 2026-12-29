"""Ties settings, agents and storage together. Used by the API, the CLI and the comparison test."""

from .agents.fake import FakeLLM
from .agents.llm import LLM, OpenAICompatible
from .agents.pipeline import analyse
from .config import Settings
from .contracts import Case
from .evidence.store import ScenarioFile, load_case, load_scenario, save_case


def make_llm(settings: Settings, file: ScenarioFile) -> LLM:
    return FakeLLM(file) if settings.llm_mode == "fake" else OpenAICompatible(settings)


def run(settings: Settings, name: str) -> Case:
    file = load_scenario(settings.scenarios_dir, name)
    case = analyse(
        file.scenario, file.evidence, make_llm(settings, file), settings.llm_token_budget
    )
    if settings.llm_mode == "live":
        save_case(settings.cases_dir, case)
    return case


def saved_or_fake(settings: Settings, name: str) -> Case:
    """A saved real run if there is one, otherwise the reference answer. Never calls a provider."""
    try:
        return load_case(settings.cases_dir, name)
    except KeyError:
        file = load_scenario(settings.scenarios_dir, name)
        return analyse(file.scenario, file.evidence, FakeLLM(file), settings.llm_token_budget)
