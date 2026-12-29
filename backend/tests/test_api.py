import pytest
from fastapi.testclient import TestClient

import markettwin.api as api
from markettwin.evals.compare import ARMS, FakeCompareLLM, Sheet, answer, score
from markettwin.evidence.store import load_case, save_case


@pytest.fixture
def client(settings):
    api.app.dependency_overrides[api.get_settings] = lambda: settings
    yield lambda host="127.0.0.1": TestClient(api.app, client=(host, 1))
    api.app.dependency_overrides.clear()


def test_scenarios_and_case(client):
    c = client()
    assert len(c.get("/api/scenarios").json()) == 6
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

    def fake_run(s, name):
        calls.append(name)
        return api.saved_or_fake(s, name)

    monkeypatch.setattr(api, "run", fake_run)
    settings.llm_mode = "live"
    headers = {"x-forwarded-for": forwarded} if forwarded else {}
    r = client(host).post("/api/cases/fitness-app/analyse", headers=headers)
    assert r.status_code == (200 if allowed else 403)
    assert bool(calls) == allowed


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
    )
    fitness, _ = load("fitness-app")
    assert not any(score(wrong, fitness).values())
    lunch, _ = load("lunch-club")
    assert "market" not in score(wrong, lunch)  # only one market, so no free point
