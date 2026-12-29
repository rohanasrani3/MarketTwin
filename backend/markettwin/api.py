from ipaddress import ip_address
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from pydantic import Field, StringConstraints

from .config import Settings
from .contracts import Case, Decision, Edits, Strict
from .engine.decide import decide
from .engine.explain import explain
from .jobs import Busy, Job, Jobs
from .service import all_ids, build_launch, run, run_launch, saved_or_fake

app = FastAPI(title="MarketTwin")
jobs = Jobs()


def get_settings() -> Settings:
    return Settings()


Config = Annotated[Settings, Depends(get_settings)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Long = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Amount = Annotated[float, Field(gt=0, le=1e12)]


class ScenarioSummary(Strict):
    id: str
    name: str


class Overview(Strict):
    live: bool  # whether the agents can call a real model
    launches: list[ScenarioSummary]


class CaseView(Strict):
    case: Case
    decision: Decision


class DecisionView(Strict):
    decision: Decision
    explanation: list[str]


class LaunchMarket(Strict):
    name: Short
    price: Amount


class Launch(Strict):
    name: Short
    product: Long
    customer: Long
    currency: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5)]
    budget: Amount
    markets: list[LaunchMarket] = Field(min_length=1, max_length=4)
    facts: list[Long] = Field(max_length=30)


def _is_local(request: Request) -> bool:
    forwarded = request.headers.get("x-forwarded-for", "")
    hosts = [request.client.host if request.client else ""]
    hosts += [h.strip() for h in forwarded.split(",") if h.strip()]
    try:
        addresses = [ip_address(h) for h in hosts]
    except ValueError:
        return False
    return all((getattr(a, "ipv4_mapped", None) or a).is_loopback for a in addresses)


def may_run(
    request: Request, settings: Config, x_markettwin: Annotated[str | None, Header()] = None
) -> None:
    """Guards everything that can spend credits.

    OpenDev bans keys used in a service that other people can call, so live runs are only accepted
    from the machine the server runs on. The custom header stops other websites open in the same
    browser from starting a run, because browsers do not let them send it.
    """
    if x_markettwin is None:
        raise HTTPException(403, "The X-MarketTwin header is missing.")
    if settings.llm_mode == "live" and not _is_local(request):
        raise HTTPException(403, "Live analysis only runs on the key owner's own machine.")


def _case(settings: Settings, name: str) -> Case:
    try:
        return saved_or_fake(settings, name)
    except KeyError:
        raise HTTPException(404, f"no launch called {name}") from None


def _start(work) -> Job:
    try:
        return jobs.start(work)
    except Busy as e:
        raise HTTPException(409, str(e)) from None


@app.get("/api/launches")
def list_launches(settings: Config) -> Overview:
    return Overview(
        live=settings.llm_mode == "live",
        launches=[
            ScenarioSummary(id=i, name=_case(settings, i).scenario.name) for i in all_ids(settings)
        ],
    )


@app.post("/api/launches", dependencies=[Depends(may_run)], status_code=202)
def new_launch(launch: Launch, settings: Config) -> Job:
    """Analyse a launch somebody typed in."""
    prices = {m.name: m.price for m in launch.markets}
    if len(prices) < len(launch.markets):
        raise HTTPException(422, "Each market needs a different name.")
    if settings.llm_mode != "live":
        raise HTTPException(409, "Analysing your own launch needs MT_LLM_MODE=live in .env.")
    scenario, evidence = build_launch(
        **launch.model_dump(exclude={"markets"}),
        prices=prices,
    )
    return _start(lambda on_step: run_launch(settings, scenario, evidence, on_step))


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


@app.post("/api/cases/{name}/analyse", dependencies=[Depends(may_run)], status_code=202)
def analyse_case(name: str, settings: Config) -> Job:
    """Run the agents again on a launch we already have."""
    _case(settings, name)
    return _start(lambda on_step: run(settings, name, on_step))


@app.get("/api/jobs/{job_id}")
def get_job(job_id: int) -> Job:
    try:
        return jobs.get(job_id)
    except KeyError:
        raise HTTPException(404, "The server restarted and lost that analysis.") from None
