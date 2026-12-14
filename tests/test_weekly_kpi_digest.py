import json
from pathlib import Path

import pytest

from ops.kpi_digest.render_weekly_kpi_digest import main, render_digest


def _sample_weekly() -> list[dict]:
    return [
        {
            "week_start_mt": "2026-12-07",
            "leads": "14",
            "leads_contacted": "0",
            "leads_uncontacted": "14",
            "first_contact_min_p50": None,
            "first_contact_min_p90": None,
            "share_contacted_within_15m": "0.0",
            "appointments_requested": "1",
            "callbacks_requested": "1",
            "qualified_leads": "1",
            "contracts": None,
            "paid_or_tagged_leads": "1",
            "ad_cost_usd": None,
            "ad_cost_per_lead_usd": None,
        },
        {
            "week_start_mt": "2026-11-02",
            "leads": 8,
            "leads_contacted": 8,
            "leads_uncontacted": 0,
            "first_contact_min_p50": 2810.8,
            "first_contact_min_p90": 8604.2,
            "share_contacted_within_15m": 0.125,
            "appointments_requested": 0,
            "callbacks_requested": 1,
            "qualified_leads": 0,
            "contracts": 2,
            "paid_or_tagged_leads": 0,
            "ad_cost_usd": 120.5,
            "ad_cost_per_lead_usd": 15.06,
        },
    ]


def _sample_sla(*, over_2h: int = 47, mirror_age_hours: int = 0) -> list[dict]:
    return [
        {
            "checked_at": "2026-12-14 13:45:08",
            "waiting_over_2h": str(over_2h),
            "waiting_over_24h": "46",
            "unassigned_waiting": "0",
            "oldest_wait_hours": "729",
            "mirror_age_hours": str(mirror_age_hours),
        }
    ]


def test_renders_nulls_honestly_and_surfaces_sla_breach() -> None:
    md = render_digest(_sample_weekly(), _sample_sla(), generated_at="2026-12-14T15:50:00Z")

    assert "READ-ONLY / PII-FREE SNAPSHOT" in md
    assert "`LEAD_SLA_BREACH`" in md
    assert "| `2026-12-07` | 14 | 0 | 14 | — | — | 0.0% | 1 | 1 | 1 | — | 1 | — | — |" in md
    assert (
        "| `2026-11-02` | 8 | 8 | 0 | 2810.8 | 8604.2 | 12.5% | 0 | 1 | 0 | 2 | 0 | $120.50 | $15.06 |"
        in md
    )
    assert "47 reachable lead(s) still marked `new`" in md


def test_stale_mirror_flags_unknown_even_when_breach_count_zero() -> None:
    md = render_digest(
        _sample_weekly(),
        _sample_sla(over_2h=0, mirror_age_hours=36),
        generated_at="2026-12-14T15:50:00Z",
    )
    assert "`UNKNOWN (STALE_MIRROR)`" in md
    assert "Lead mirror age is 36h (> 30h)" in md


def test_empty_sla_rows_marks_sla_unknown() -> None:
    md = render_digest(_sample_weekly(), [], generated_at="2026-12-14T15:50:00Z")
    assert "`UNKNOWN`" in md


def test_refuses_empty_weekly_rows() -> None:
    with pytest.raises(ValueError, match="non-empty"):
        render_digest([], _sample_sla(), generated_at="2026-12-14T15:50:00Z")


@pytest.mark.parametrize("pii_key", ["email", "phone", "name", "ssn", "buyer_ssn", "client_ip"])
def test_rejects_pii_keys_in_weekly_or_sla_rows(pii_key: str) -> None:
    weekly = _sample_weekly()
    weekly[0][pii_key] = "redacted"
    with pytest.raises(ValueError, match="forbidden PII key"):
        render_digest(weekly, _sample_sla(), generated_at="2026-12-14T15:50:00Z")

    sla = _sample_sla()
    sla[0][pii_key] = "redacted"
    with pytest.raises(ValueError, match="forbidden PII key"):
        render_digest(_sample_weekly(), sla, generated_at="2026-12-14T15:50:00Z")


def test_cli_fixture_roundtrip(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    fixture = tmp_path / "kpi.json"
    fixture.write_text(
        json.dumps(
            {
                "generated_at": "2026-12-14T15:50:00Z",
                "weekly": _sample_weekly(),
                "sla": _sample_sla(over_2h=0, mirror_age_hours=0),
            }
        ),
        encoding="utf-8",
    )
    rc = main(["--fixture", str(fixture)])
    assert rc == 0
    captured = capsys.readouterr().out
    assert "`OK`" in captured
    assert "`2026-12-07`" in captured
