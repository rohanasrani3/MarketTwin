import pytest

from markettwin.config import Settings
from markettwin.contracts import Edits, Key, Market, Status, Support
from markettwin.engine.decide import decide, triangular_cdf
from markettwin.engine.explain import explain
from markettwin.engine.model import net_return, payback_months
from markettwin.evals.compare import reference_decision
from markettwin.evidence.store import load_scenario, scenario_ids

SCENARIOS = scenario_ids(Settings(_env_file=None).scenarios_dir)
VALUES = {
    Key.VARIABLE_COST: 19,
    Key.CAC: 200,
    Key.LIFETIME_MONTHS: 5,
    Key.FIXED_COST: 1000,
    Key.PRICE_SENSITIVITY: 1,
}


def test_hand_calculated_return():
    m = Market(name="HK", price=119, reference_price=119)
    # (5000 - 1000) / 200 = 20 customers x HK$100 margin x 5 months - 5000
    assert net_return(m, 5000, VALUES) == pytest.approx(5000)
    assert payback_months(m, 5000, VALUES) == pytest.approx(2)


def test_higher_price_costs_more_per_customer():
    m = Market(name="HK", price=238, reference_price=119)
    # cac doubles to 400: 10 customers x 219 x 5 - 5000
    assert net_return(m, 5000, VALUES) == pytest.approx(5950)


def test_triangular_cdf():
    assert triangular_cdf(0, 0, 5, 10) == 0
    assert triangular_cdf(5, 0, 5, 10) == pytest.approx(0.5)
    assert triangular_cdf(10, 0, 5, 10) == 1
    assert triangular_cdf(5, 0, 0, 10) == pytest.approx(0.75)


@pytest.mark.parametrize("name", SCENARIOS)
def test_scenario_answer_key_matches_engine(settings, name):
    file = load_scenario(settings.scenarios_dir, name)
    d = reference_decision(file)
    assert d.status == file.expected.status
    if file.expected.market:
        assert d.market == file.expected.market
        assert [a.key for a in d.markets[0].assumptions if a.critical] == file.expected.critical


def test_flip_value_is_break_even(load):
    _, case = load("fitness-app")
    r = next(a for a in decide(case).markets[0].assumptions if a.key == Key.LIFETIME_MONTHS)
    assert r.flip_value == pytest.approx(2.5, abs=1e-6)
    m = case.scenario.markets[0]
    at_flip = net_return(m, 5000, {**VALUES, Key.LIFETIME_MONTHS: r.flip_value})
    assert at_flip == pytest.approx(0, abs=1e-3)


def test_removing_evidence_changes_the_decision_and_says_why(load):
    _, case = load("exam-tutoring")
    edits = Edits(removed_evidence=["terms"])
    before, after = decide(case), decide(case, edits)
    assert (before.status, after.status) == (Status.PROCEED, Status.TEST_FIRST)
    assert after.next_experiment.experiment.key == Key.LIFETIME_MONTHS
    text = " ".join(explain(case, before, after, edits))
    assert "changed from Proceed to Test First" in text
    assert "months a customer stays went from verified to unverified" in text
    assert "launching now could lose HK$8,800" in text
    assert "Next: Prepaid pilot" in text


def test_price_changes_reach_every_status(load):
    _, case = load("exam-tutoring")

    def at(price):
        return decide(case, Edits(prices={"Hong Kong": price})).status

    assert at(600) == Status.PROCEED
    # cac 283, 56 customers: +HK$5,400 at base, but -HK$5,900 if tutors cost HK$290
    assert at(340) == Status.TEST_FIRST
    assert at(200) == Status.DONT_PROCEED


def test_raising_the_price_is_not_free_money(load):
    _, case = load("fitness-app")
    d = decide(case, Edits(prices={"Hong Kong": 2000}))
    hk = next(m for m in d.markets if m.market == "Hong Kong")
    assert hk.status != Status.PROCEED


def test_support_levels(load):
    _, case = load("lunch-club")
    support = {a.key: a.support for a in decide(case).markets[0].assumptions}
    assert support[Key.CAC] == Support.VERIFIED
    assert support[Key.VARIABLE_COST] == Support.PARTIAL


def test_tests_over_the_spending_limit_are_not_recommended(load):
    _, case = load("fitness-app")
    for e in case.experiments:
        e.cost = 1501
    d = decide(case)
    assert d.status == Status.DONT_PROCEED
    assert "no affordable test" in d.reason


@pytest.mark.parametrize("edits", [Edits(prices={"Mars": 5}), Edits(prices={"Hong Kong": 0})])
def test_bad_edits_are_rejected(load, edits):
    _, case = load("fitness-app")
    with pytest.raises(ValueError):
        decide(case, edits)
