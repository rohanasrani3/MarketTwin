"""A stand-in model that answers from a scenario's reference section. Costs nothing."""

import json

from ..evidence.store import ScenarioFile
from .llm import Reply


class FakeLLM:
    model = "fake"

    def __init__(self, file: ScenarioFile):
        ref = file.reference
        assumptions = [a.model_dump(mode="json") for a in ref.assumptions]
        experiments = [e.model_dump(mode="json") for e in ref.experiments]
        findings = [
            {"evidence_id": i, "market": a.market, "key": a.key, "note": a.rationale}
            for a in ref.assumptions
            for i in a.evidence_ids
        ]
        self._answers = {
            "researcher": {"findings": findings},
            "analyst": {"assumptions": assumptions},
            "analyst-revision": {"assumptions": assumptions},
            "reviewer": {
                "challenges": [c.model_dump(mode="json") for c in ref.challenges],
                "experiments": experiments,
            },
        }

    def complete(self, role: str, messages: list[dict[str, str]]) -> Reply:
        return Reply(json.dumps(self._answers[role]))
