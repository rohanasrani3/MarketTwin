from ipaddress import ip_address
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request

from .agents.llm import LLMError
from .config import Settings
from .contracts import Case, Decision, Edits, Strict
from .engine.decide import decide
from .engine.explain import explain
from .evidence.store import scenario_ids
from .service import run, saved_or_fake

app = FastAPI(title="MarketTwin")


def get_settings() -> Settings:
    return Settings()


Config = Annotated[Settings, Depends(get_settings)]


class ScenarioSummary(Strict):
    id: str
    name: str


class CaseView(Strict):
    case: Case
    decision: Decision


class DecisionView(Strict):
    decision: Decision
    explanation: list[str]


def _is_local(request: Request) -> bool:
    forwarded = request.headers.get("x-forwarded-for", "")
    hosts = [request.client.host if request.client else ""]
    hosts += [h.strip() for h in forwarded.split(",") if h.strip()]
    try:
        addresses = [ip_address(h) for h in hosts]
    except ValueError:
        return False
    return all((getattr(a, "ipv4_mapped", None) or a).is_loopback for a in addresses)


def _case(settings: Settings, name: str) -> Case:
    try:
        return saved_or_fake(settings, name)
    except KeyError:
        raise HTTPException(404, f"no scenario called {name}") from None


@app.get("/api/scenarios")
def list_scenarios(settings: Config) -> list[ScenarioSummary]:
    return [
        ScenarioSummary(id=i, name=_case(settings, i).scenario.name)
        for i in scenario_ids(settings.scenarios_dir)
    ]


@app.get("/api/cases/{name}")
def get_case(name: str, settings: Config) -> CaseView:
    case = _case(settings, name)
    return CaseView(case=case, decision=decide(case))


@app.post("/api/cases/{name}/decision")
def edit_case(name: str, edits: Edits, settings: Config) -> DecisionView:
    """Recalculate after an edit. Pure arithmetic: no model call, works offline."""
    case = _case(settings, name)
    try:
        after = decide(case, edits)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    return DecisionView(decision=after, explanation=explain(case, decide(case), after, edits))


@app.post("/api/cases/{name}/analyse")
def analyse_case(name: str, request: Request, settings: Config) -> CaseView:
    """Run the agents again.

    OpenDev bans keys used in a service that other people can call, so live runs are only accepted
    from the machine the server runs on. Everyone else sees saved cases.
    """
    if settings.llm_mode == "live" and not _is_local(request):
        raise HTTPException(403, "Live analysis only runs on the key owner's own machine.")
    try:
        case = run(settings, name)
    except KeyError:
        raise HTTPException(404, f"no scenario called {name}") from None
    except LLMError as e:
        raise HTTPException(502, str(e)) from None
    return CaseView(case=case, decision=decide(case))
