import csv
import json

import pytest

from markettwin.evals import compare
from markettwin.evals.compare import ARMS, HARD, FakeCompareLLM, answer, read_key, score, sheet_from
from markettwin.evidence.store import load_scenario, scenario_ids

FILES = {n: load_scenario(HARD, n) for n in scenario_ids(HARD)}
HEADER = "scenario,status,market,test_first,flip_low,flip_high,your_reasons\n"


def test_hard_scenarios_give_nothing_away():
    assert len(FILES) == 4
    for file in FILES.values():
        assert file.reference is None and file.expected is None
        assert all(e.kind is None for e in file.evidence)


@pytest.mark.parametrize("arm", ARMS)
def test_unlabelled_evidence_works_in_every_setup(load, arm):
    file, _ = load("lunch-club")
    llm = FakeCompareLLM(file)
    kinds = {e.id: e.kind for e in file.evidence}
    for role in ("researcher", "combined", "combined-review"):
        llm._answers[role]["evidence_kinds"] = kinds
    file.evidence = [e.model_copy(update={"kind": None}) for e in file.evidence]
    sheet, _ = answer(arm, file, llm, 1000)
    file.expected.flip_low, file.expected.flip_high = 900, 1000
    assert all(score(sheet, file).values())


def test_blank_key_rows_are_skipped_and_filled_rows_are_read(tmp_path):
    path = tmp_path / "key.csv"
    path.write_text(
        HEADER + "plant-box,,,,,,\ncoding-club,Test First,Hong Kong,cac;fixed_cost,900,1500,Why\n"
        "phone-cover,Don\u2019t Proceed,,,,,\n",
        encoding="utf-8-sig",
    )
    key = read_key(path, FILES)
    assert set(key) == {"coding-club", "phone-cover"}
    assert key["coding-club"].critical == ["cac", "fixed_cost"]
    assert key["coding-club"].flip_high == 1500
    assert key["phone-cover"].status == "Don't Proceed"


@pytest.mark.parametrize(
    ("row", "message"),
    [
        ("plant-box,Maybe,,,,,", "line 2: check status"),
        ("plant-box,Test First,Mars,cac,,,", "market must be one of"),
        ("plant-box,Test First,Singapore,,,,", "needs a test_first"),
        ("plant-box,Test First,Singapore,cac,5,,", "both flip values"),
    ],
)
def test_key_mistakes_are_explained(tmp_path, row, message):
    path = tmp_path / "key.csv"
    path.write_text(HEADER + row + "\n", encoding="utf-8")
    with pytest.raises(SystemExit, match=message):
        read_key(path, FILES)


def test_review_sheet_is_blind_and_tallies_back(load, tmp_path):
    file, _ = load("fitness-app")
    sheet = sheet_from(compare.reference_decision(file)).model_dump(mode="json")
    rows = [
        {"scenario": "fitness-app", "setup": arm, "answer": sheet | {"test_name": f"=T{i}"}}
        for i, arm in enumerate(ARMS)
    ]
    review = tmp_path / "x-review.csv"
    assert compare.write_review(review, rows, {"fitness-app": file}) == 3
    (tmp_path / "x.json").write_text(json.dumps({"rows": rows}), encoding="utf-8")
    text = review.read_text(encoding="utf-8-sig")
    assert not any(arm in text for arm in ARMS)
    assert "'=T0" in text

    with review.open(encoding="utf-8-sig", newline="") as f:
        cells = list(csv.DictReader(f))
    for c in cells:
        c[compare.REVIEW_QUESTIONS[0]] = "Yes"
        c[compare.REVIEW_QUESTIONS[1]] = "no" if c["test"] == "'=T0" else "y"
    with review.open("w", encoding="utf-8", newline="") as f:
        out = csv.DictWriter(f, cells[0])
        out.writeheader()
        out.writerows(cells)
    lines = [x.split() for x in compare.tally(review).splitlines()[1:]]
    assert lines == [
        ["one-ai", "1", "1", "0", "0"],
        ["one-ai+engine", "1", "1", "1", "1"],
        ["three-agents", "1", "1", "1", "1"],
    ]
