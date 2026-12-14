import copy
import json
from pathlib import Path

import pytest

from scripts.google_ads_launch_draft import contract_sha256
from scripts.render_google_ads_campaign_sheet import (
    DEFAULT_OUTPUT,
    main,
    render_campaign_sheet,
)

ROOT = Path(__file__).resolve().parents[1]
DRAFT_PATH = ROOT / "config" / "google_ads_launch_draft.json"


def _draft() -> dict:
    return json.loads(DRAFT_PATH.read_text(encoding="utf-8"))


def test_checked_in_campaign_sheet_matches_contract_exactly() -> None:
    assert main(["--check"]) == 0
    doc = DEFAULT_OUTPUT.read_text(encoding="utf-8")
    digest = contract_sha256(_draft())
    assert digest in doc
    assert "PAUSED / ZERO-SPEND DRAFT" in doc


def test_rendered_sheet_includes_all_reviewed_contract_details() -> None:
    draft = _draft()
    rendered = render_campaign_sheet(draft)

    assert "THO | Search | High Intent | Huffman | Draft" in rendered
    assert "$5" in rendered
    assert "$10" in rendered
    assert "$152" in rendered
    assert "10685 FM 1960 East" in rendered
    assert "50 miles" in rendered
    assert "Local Inventory" in rendered
    assert "Showroom Tours" in rendered
    assert "[manufactured homes huffman tx]" in rendered
    assert '"manufactured home lot near me"' in rendered
    assert '"mobile home park"' in rendered
    assert "[rv]" in rendered
    assert "https://www.texashomeoutlet.com/inventory" in rendered
    assert "https://www.texashomeoutlet.com/appointments" in rendered
    assert "schedule_appointment" in rendered
    assert "generate_lead" in rendered
    for group in draft["campaign"]["ad_groups"]:
        rsa = group["responsive_search_ad"]
        for headline in rsa["headlines"]:
            assert headline in rendered
        for desc in rsa["descriptions"]:
            assert desc in rendered
    for chk in draft["readiness"]["hard_checks"]:
        assert chk in rendered


def test_check_detects_drift(tmp_path: Path) -> None:
    stale = tmp_path / "sheet.md"
    stale.write_text("# stale sheet\n", encoding="utf-8")
    assert main(["--check", "--output", str(stale)]) == 1


def test_refuses_to_render_enabled_or_approved_or_oversized_copy() -> None:
    enabled = copy.deepcopy(_draft())
    enabled["campaign"]["status"] = "ENABLED"
    with pytest.raises(ValueError, match="PAUSED"):
        render_campaign_sheet(enabled)

    spend = copy.deepcopy(_draft())
    spend["deployment"]["spend_authorized"] = True
    with pytest.raises(ValueError, match="spend_authorized"):
        render_campaign_sheet(spend)

    approved = copy.deepcopy(_draft())
    approved["activation_gate"]["approved"] = True
    with pytest.raises(ValueError, match="approved"):
        render_campaign_sheet(approved)

    bad_rsa = copy.deepcopy(_draft())
    bad_rsa["campaign"]["ad_groups"][0]["responsive_search_ad"]["headlines"][0] = "X" * 31
    with pytest.raises(ValueError, match="1-30 characters"):
        render_campaign_sheet(bad_rsa)

    bad_desc = copy.deepcopy(_draft())
    bad_desc["campaign"]["ad_groups"][0]["responsive_search_ad"]["descriptions"][0] = "Y" * 91
    with pytest.raises(ValueError, match="1-90 characters"):
        render_campaign_sheet(bad_desc)
