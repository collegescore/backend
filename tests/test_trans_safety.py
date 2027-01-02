import sys
from pathlib import Path

import pytest

from scripts import trans_safety


def test_template_and_build_state_rows(tmp_path: Path):
    tpl = tmp_path / "state_trans_safety.csv"
    trans_safety.write_template(tpl, "2027-01-01")
    text = tpl.read_text(encoding="utf-8")
    assert "WA," in text
    assert "DC," in text

    rows = trans_safety.build_state_rows(
        [
            {
                "state": "wa",
                "map_tier": "high",
                "map_score": "21.5",
                "erin_adult_tier": "safest",
                "erin_youth_tier": "safest",
                "erin_url": "https://www.erininthemorning.com/",
                "notes": "Shield law in effect.",
                "as_of": "2027-01-01",
            },
            {
                "state": "OR",
                "map_tier": "",
                "map_score": "",
                "erin_adult_tier": "",
                "erin_youth_tier": "",
                "erin_url": "",
                "notes": "",
                "as_of": "2027-01-01",
            },
        ]
    )
    assert len(rows) == 1
    assert rows[0]["state"] == "WA"
    assert rows[0]["data"]["map_tier"] == "high"
    assert rows[0]["data"]["map_score"] == 21.5
    assert rows[0]["data"]["map_url"].endswith("/WA")
    assert rows[0]["data"]["erin_adult_tier"] == "safest"

    with pytest.raises(ValueError, match="Unknown US state"):
        trans_safety.build_state_rows(
            [{"state": "ZZ", "map_tier": "high", "as_of": "2027-01-01"}]
        )


def test_real_tables_requires_confirmation(monkeypatch, tmp_path: Path):
    csv_path = tmp_path / "s.csv"
    trans_safety.write_template(csv_path, "2027-01-01")
    monkeypatch.setenv("USE_TEST_TABLES", "false")
    monkeypatch.setattr(sys, "argv", ["trans_safety", str(csv_path), "--apply"])
    monkeypatch.setattr(
        trans_safety, "get_supabase", lambda: pytest.fail("connected to Supabase")
    )
    with pytest.raises(SystemExit):
        trans_safety.main()
