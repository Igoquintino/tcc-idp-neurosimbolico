import json

import pytest

from app.services.mock_fixtures import (
    FixtureNotFoundError,
    load_fixture,
    load_jev_fixture,
    load_vlm_fixture,
)


def test_load_vlm_fixture_deterministically() -> None:
    first = load_vlm_fixture("tally_batch_ok")
    second = load_vlm_fixture("tally_batch_ok.json")

    assert first == second
    assert first["model"] == "@cf/google/gemma-4-26b-a4b-it"
    content = json.loads(first["choices"][0]["message"]["content"])
    assert len(content["cells"]) == 3
    assert content["cells"][0] == {
        "cell_id": "b1-r1-OVOS_INT",
        "total": 7,
        "subgroups": [4, 3],
        "legible": True,
    }


def test_load_jev_fixture_deterministically() -> None:
    first = load_jev_fixture("row_warning_low_conf")
    second = load_jev_fixture("row_warning_low_conf.json")

    assert first == second
    assert first["model"] == "typesafe/jev-1.14"
    assert first["answers"]["OVOS_INT_plausivel"]["noul"] == 0.62
    assert 0.0 <= first["answers"]["N_AVES_plausivel"]["noul"] <= 1.0


def test_missing_fixture_raises_clear_error() -> None:
    with pytest.raises(FixtureNotFoundError) as exc_info:
        load_fixture("vlm", "inexistente")

    msg = str(exc_info.value)
    assert "vlm/inexistente.json" in msg


@pytest.mark.parametrize("bad_name", ["", "   ", "../jev/row_warning_low_conf", "a/b"])
def test_invalid_fixture_name_rejected(bad_name: str) -> None:
    with pytest.raises(ValueError):
        load_fixture("vlm", bad_name)


def test_invalid_category_rejected() -> None:
    with pytest.raises(ValueError):
        load_fixture("unknown", "tally_batch_ok")  # type: ignore[arg-type]
