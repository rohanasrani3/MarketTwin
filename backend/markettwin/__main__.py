"""Run one analysis from the terminal: python -m markettwin fitness-app"""

import argparse
import sys

from .agents.llm import LLMError
from .config import Settings
from .contracts import Edits
from .engine.decide import decide
from .engine.explain import explain
from .evidence.store import scenario_ids
from .service import run


def main() -> int:
    settings = Settings()
    parser = argparse.ArgumentParser(prog="markettwin")
    parser.add_argument("scenario", choices=scenario_ids(settings.scenarios_dir))
    name = parser.parse_args().scenario
    try:
        case = run(settings, name)
    except LLMError as e:
        print(f"Failed: {e}", file=sys.stderr)
        return 1
    decision = decide(case)
    print(f"{case.scenario.name} (model: {case.model})")
    print(f"{decision.status}: {decision.market}. {decision.reason}")
    for line in explain(case, decision, decision, Edits()):
        print(f"- {line}")
    for s in case.steps:
        print(f"  {s.role}: {s.input_tokens} in, {s.output_tokens} out, {s.attempts} attempt(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
