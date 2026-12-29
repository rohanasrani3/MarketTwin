"""Loads scenario files and saved cases.

The market data owner can replace `load_scenario`'s evidence with live collection, as long as it
returns the same Evidence format.
"""

import re
from pathlib import Path

from ..contracts import (
    Assumption,
    Case,
    Challenge,
    Evidence,
    Experiment,
    Key,
    Scenario,
    Status,
    Strict,
)


class Reference(Strict):
    """A model answer. It drives the fake LLM and is never shown to a real one."""

    assumptions: list[Assumption]
    challenges: list[Challenge]
    experiments: list[Experiment]


class Expected(Strict):
    """The answer key for the comparison test."""

    status: Status
    market: str | None  # None when no market is worth entering
    critical: list[Key]
    trap: str = ""
    # Where the critical number flips the result. Without it, the reference answer decides.
    flip_low: float | None = None
    flip_high: float | None = None


class ScenarioFile(Strict):
    scenario: Scenario
    evidence: list[Evidence]
    reference: Reference | None = None  # the hard scenarios have neither
    expected: Expected | None = None


def _path(folder: Path, name: str) -> Path:
    if not re.fullmatch(r"[a-z0-9-]+", name):
        raise KeyError(name)
    path = folder / f"{name}.json"
    if not path.is_file():
        raise KeyError(name)
    return path


def scenario_ids(folder: Path) -> list[str]:
    return sorted(p.stem for p in folder.glob("*.json"))


def load_scenario(folder: Path, name: str) -> ScenarioFile:
    return ScenarioFile.model_validate_json(_path(folder, name).read_text(encoding="utf-8"))


def load_case(folder: Path, name: str) -> Case:
    return Case.model_validate_json(_path(folder, name).read_text(encoding="utf-8"))


def save_case(folder: Path, case: Case) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{case.scenario.id}.json"
    path.write_text(case.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return path
