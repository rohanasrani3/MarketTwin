import threading
import time

import pytest
from fastapi.testclient import TestClient

import markettwin.api as api
import markettwin.service as service
from markettwin.agents.fake import FakeLLM
from markettwin.agents.llm import LLMError
from markettwin.evals.compare import ARMS, FakeCompareLLM, Sheet, answer, score
from markettwin.evidence.store import load_case, save_case

HEADER = {"X-MarketTwin": "1"}


def wait(client, response):
    assert response.status_code == 202, response.text
    for _ in range(200):
        job = client.get(f"/api/jobs/{response.json()['id']}").json()
        if job["state"] != "running":
            return job
        time.sleep(0.01)
    raise AssertionError("the job did not finish")


@pytest.fixture
def client(settings, monkeypatch):
    monkeypatch.setattr(api, "jobs", api.Jobs())
    api.app.dependency_overrides[api.get_settings] = lambda: settings
    yield lambda host="127.0.0.1": TestClient(api.app, client=(host, 1))
    api.app.dependency_overrides.clear()


def test_scenarios_and_case(client):
    c = client()
    overview = c.get("/api/launches").json()
    assert len(overview["launches"]) == 6
    assert overview["live"] is False
    body = c.get("/api/cases/fitness-app").json()
    assert body["decision"]["status"] == "Test First"
    assert "expected" not in body and "reference" not in body


def test_edit_explains_the_change(client):
    r = client().post(
        "/api/cases/exam-tutoring/decision", json={"prices": {}, "removed_evidence": ["terms"]}
    )
    assert r.json()["decision"]["status"] == "Test First"
    assert "changed from Proceed" in r.json()["explanation"][0]


def test_bad_requests(client):
    c = client()
    assert c.get("/api/cases/nope").status_code == 404
    assert c.get("/api/cases/..%2F..%2F.env").status_code == 404
    bad = {"prices": {"Hong Kong": -1}}
    assert c.post("/api/cases/fitness-app/decision", json=bad).status_code == 422


@pytest.mark.parametrize(
    ("host", "forwarded", "allowed"),
    [
        ("127.0.0.1", None, True),
        ("::1", "::ffff:127.0.0.1", True),
        ("203.0.113.5", None, False),
        ("127.0.0.1", "203.0.113.5", False),
        ("127.0.0.1", "127.0.0.1, 203.0.113.5", False),
        ("127.0.0.1", "nonsense", False),
    ],
)
def test_live_runs_only_from_the_same_machine(
    client, settings, monkeypatch, host, forwarded, allowed
):
    calls = []

    def fake_run(s, name, on_step):
        calls.append(name)
        return api.saved_or_fake(s, name)

    monkeypatch.setattr(api, "run", fake_run)
    settings.llm_mode = "live"
    headers = HEADER | ({"x-forwarded-for": forwarded} if forwarded else {})
    c = client(host)
    r = c.post("/api/cases/fitness-app/analyse", headers=headers)
    assert r.status_code == (202 if allowed else 403)
    if allowed:
        assert wait(c, r)["state"] == "done"
    assert bool(calls) == allowed


def test_other_websites_cannot_start_a_run(client):
    r = client().post("/api/cases/fitness-app/analyse")
    assert r.status_code == 403


LAUNCH = {
    "name": "Tea bar 茶",
    "product": "Tea",
    "customer": "Students",
    "currency": "HK$",
    "budget": 5000,
    "markets": [{"name": "Hong Kong", "price": 119}],
    "facts": ["Six people paid HK$119."],
}


def test_new_launch_is_judged_saved_and_listed(client, settings, monkeypatch, load):
    """The agents get unlabelled facts and must judge them before the engine runs."""
    file, _ = load("exam-tutoring")
    seen = {}

    class Model(FakeLLM):
        def complete(self, role, messages):
            seen[role] = messages[1]["content"]
            return super().complete(role, messages)

    def make(_settings):
        llm = Model(file)
        for a in llm._answers["analyst"]["assumptions"]:
            a["evidence_ids"] = ["fact-1"] if a["key"] == "cac" else []
        llm._answers["researcher"] = {"findings": [], "evidence_kinds": {"fact-1": "proxy"}}
        return llm

    monkeypatch.setattr(service, "OpenAICompatible", make)
    settings.llm_mode = "live"
    c = client()
    job = wait(c, c.post("/api/launches", json=LAUNCH, headers=HEADER))
    assert job["state"] == "done", job
    assert job["case_id"].startswith("my-tea-bar-")
    assert '"kind": null' in seen["researcher"]
    assert '"kind": "proxy"' in seen["analyst"]

    view = c.get(f"/api/cases/{job['case_id']}").json()
    support = {a["key"]: a["support"] for a in view["decision"]["markets"][0]["assumptions"]}
    assert support["cac"] == "partial"
    assert support["lifetime_months"] == "unverified"
    assert view["case"]["evidence"][0]["synthetic"] is False
    assert c.get("/api/launches").json()["launches"][-1]["name"] == "Tea bar 茶"


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({}, 409),  # fake mode has no answer for a new idea
        ({"budget": 0}, 422),
        ({"name": "  "}, 422),
        ({"markets": []}, 422),
        ({"markets": [{"name": "HK", "price": 1}, {"name": "HK", "price": 2}]}, 422),
    ],
)
def test_launches_that_cannot_run(client, change, code):
    assert client().post("/api/launches", json=LAUNCH | change, headers=HEADER).status_code == code


def test_one_run_at_a_time_and_failures_are_reported(client, monkeypatch):
    release = threading.Event()

    def slow(s, name, on_step):
        on_step("analyst")
        release.wait(5)
        raise LLMError("provider returned 524")

    monkeypatch.setattr(api, "run", slow)
    c = client()
    first = c.post("/api/cases/fitness-app/analyse", headers=HEADER)
    assert c.post("/api/cases/fitness-app/analyse", headers=HEADER).status_code == 409
    release.set()
    job = wait(c, first)
    assert (job["state"], job["step"], job["error"]) == (
        "failed",
        "analyst",
        "provider returned 524",
    )


def test_saved_cases_are_used(client, settings, load):
    _, case = load("fitness-app")
    case.model = "saved-run"
    save_case(settings.cases_dir, case)
    assert load_case(settings.cases_dir, "fitness-app") == case
    assert client().get("/api/cases/fitness-app").json()["case"]["model"] == "saved-run"


@pytest.mark.parametrize("arm", ARMS)
def test_comparison_setups_run(load, arm):
    file, _ = load("fitness-app")
    sheet, _ = answer(arm, file, FakeCompareLLM(file), 1000)
    assert all(score(sheet, file).values())


def test_scoring_punishes_wrong_answers(load):
    wrong = Sheet(
        status="Proceed",
        market="Singapore",
        critical_assumption=None,
        flip_value=None,
        test_cost=None,
        test_name=None,
        test_method=None,
        test_days=None,
    )
    fitness, _ = load("fitness-app")
    assert not any(score(wrong, fitness).values())
    lunch, _ = load("lunch-club")
    assert "market" not in score(wrong, lunch)  # only one market, so no free point
