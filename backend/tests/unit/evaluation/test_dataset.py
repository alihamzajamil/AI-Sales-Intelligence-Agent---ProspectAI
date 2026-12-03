import hashlib
import json
from pathlib import Path

import pytest

from app.models.enums import Seniority
from evaluation.build_dataset import build
from evaluation.dataset import TruthAttributes, label, load_dataset, to_facts

DATASET = Path(__file__).resolve().parents[3] / "datasets" / "leads.json"


def _truth(**overrides: object) -> TruthAttributes:
    values: dict[str, object] = {
        "industry": "Manufacturing",
        "employee_count": 1200,
        "country": "Germany",
        "department": "finance",
        "seniority": Seniority.DIRECTOR,
        "need": "strong",
        **overrides,
    }
    return TruthAttributes.model_validate(values)


def test_a_lead_meeting_every_condition_is_qualified() -> None:
    result = label(_truth())
    assert result.qualified and result.failed_conditions == []


@pytest.mark.parametrize(
    ("overrides", "condition"),
    [
        ({"industry": "Software & SaaS"}, 1),
        ({"employee_count": 199}, 2),
        ({"employee_count": 5001}, 2),
        ({"country": "Brazil"}, 3),
        ({"department": "sales"}, 4),
        ({"seniority": Seniority.INDIVIDUAL_CONTRIBUTOR}, 4),
        ({"need": "none"}, 5),
        ({"need": "disqualified"}, 5),
    ],
)
def test_each_condition_is_enforced(overrides: dict[str, object], condition: int) -> None:
    result = label(_truth(**overrides))
    assert not result.qualified
    assert result.failed_conditions == [condition]


def test_adjacent_industries_and_range_boundaries_qualify() -> None:
    assert label(_truth(industry="Construction")).qualified
    assert label(_truth(employee_count=200)).qualified
    assert label(_truth(employee_count=5000)).qualified


def test_committed_dataset_is_exactly_what_the_generator_produces() -> None:
    """Guards against hand-edits: the published file must be reproducible from the script."""
    regenerated = json.dumps(build().model_dump(mode="json"), indent=2) + "\n"
    assert (
        hashlib.sha256(regenerated.encode()).hexdigest()
        == hashlib.sha256(DATASET.read_bytes()).hexdigest()
    )


def test_dataset_meets_the_brief() -> None:
    dataset, sha = load_dataset(DATASET)
    qualified = sum(i.label.qualified for i in dataset.items)
    assert len(dataset.items) >= 100
    assert 0.25 <= qualified / len(dataset.items) <= 0.5
    assert len({i.id for i in dataset.items}) == len(dataset.items)
    assert len(sha) == 64
    tags = {t for i in dataset.items for t in i.tags}
    assert {"near_miss", "edge_case", "injection", "missing_size", "missing_revenue"} <= tags


def test_hidden_facts_stay_hidden_from_the_scorer() -> None:
    dataset, _ = load_dataset(DATASET)
    hidden = [i for i in dataset.items if "missing_size" in i.tags]
    assert hidden
    for item in hidden:
        assert to_facts(item).employee_count is None
        assert item.label.truth.employee_count > 0  # the label still knows the real size


def test_a_tampered_label_is_rejected(tmp_path: Path) -> None:
    data = json.loads(DATASET.read_text())
    data["items"][0]["label"]["qualified"] = not data["items"][0]["label"]["qualified"]
    tampered = tmp_path / "leads.json"
    tampered.write_text(json.dumps(data))

    with pytest.raises(ValueError, match="disagrees with the labelling rule"):
        load_dataset(tampered)


def test_generation_is_deterministic_and_seed_dependent() -> None:
    assert build(seed=7).model_dump() == build(seed=7).model_dump()
    assert build(seed=7).model_dump() != build(seed=8).model_dump()
