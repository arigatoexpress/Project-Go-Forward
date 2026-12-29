import json
from pathlib import Path

import pytest

from ops.kpi_digest.render_weekly_kpi_digest import fetch_from_bigquery, main, render_digest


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


@pytest.mark.parametrize("pii_key", ["Email", "  PHONE  ", "Buyer_SSN", "Address"])
def test_rejects_pii_key_case_and_whitespace_variants(pii_key: str) -> None:
    weekly = _sample_weekly()
    weekly[0][pii_key] = "redacted"
    with pytest.raises(ValueError, match="forbidden PII key"):
        render_digest(weekly, _sample_sla(), generated_at="2026-12-14T15:50:00Z")


def test_rejects_nested_pii_keys_without_echoing_values() -> None:
    weekly = _sample_weekly()
    weekly[0]["meta"] = {"email": "jane@example.com", "ssn": "123-45-6789"}
    with pytest.raises(ValueError, match="forbidden PII key") as exc:
        render_digest(weekly, _sample_sla(), generated_at="2026-12-14T15:50:00Z")
    assert "jane@example.com" not in str(exc.value)
    assert "123-45-6789" not in str(exc.value)


def test_rejects_free_text_in_date_fields_without_echoing_values() -> None:
    sla = _sample_sla()
    sla[0]["checked_at"] = "Jane Doe jane@example.com 555-010-0199 123-45-6789"
    with pytest.raises(ValueError, match="forbidden PII value") as exc:
        render_digest(_sample_weekly(), sla, generated_at="2026-12-14T15:50:00Z")
    message = str(exc.value)
    assert "jane@example.com" not in message
    assert "555-010-0199" not in message
    assert "123-45-6789" not in message
    assert "Jane Doe" not in message

    weekly = _sample_weekly()
    weekly[0]["week_start_mt"] = {"email": "jane@example.com"}
    with pytest.raises(ValueError, match="forbidden PII key") as nested:
        render_digest(weekly, _sample_sla(), generated_at="2026-12-14T15:50:00Z")
    assert "jane@example.com" not in str(nested.value)


def test_rejects_pii_shaped_free_text_columns_without_echoing_values() -> None:
    weekly = _sample_weekly()
    weekly[0]["comments"] = "Call Jane Doe at 555-010-0199 or jane@example.com"
    with pytest.raises(ValueError, match="forbidden PII value") as exc:
        render_digest(weekly, _sample_sla(), generated_at="2026-12-14T15:50:00Z")
    assert "jane@example.com" not in str(exc.value)
    assert "555-010-0199" not in str(exc.value)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("leads", "5550100199"),
        ("leads", 5550100199),
        ("leads", "15550100199"),
        ("leads", 15550100199),
        ("leads", "123456789"),
        ("leads", 123456789),
        ("comments", "5550100199"),
    ],
)
def test_rejects_unseparated_ssn_or_phone_numeric_values(field: str, value: str | int) -> None:
    weekly = _sample_weekly()
    weekly[0][field] = value
    with pytest.raises(ValueError, match="forbidden PII value") as exc:
        render_digest(weekly, _sample_sla(), generated_at="2026-12-14T15:50:00Z")
    assert str(value) not in str(exc.value)

    sla = _sample_sla()
    sla[0]["waiting_over_2h"] = value
    with pytest.raises(ValueError, match="forbidden PII value") as sla_exc:
        render_digest(_sample_weekly(), sla, generated_at="2026-12-14T15:50:00Z")
    assert str(value) not in str(sla_exc.value)


def test_real_kpi_metrics_still_render_after_numeric_pii_hardening() -> None:
    md = render_digest(_sample_weekly(), _sample_sla(), generated_at="2026-12-14T15:50:00Z")
    assert "| `2026-12-07` | 14 | 0 | 14 | — | — | 0.0% | 1 | 1 | 1 | — | 1 | — | — |" in md
    assert (
        "| `2026-11-02` | 8 | 8 | 0 | 2810.8 | 8604.2 | 12.5% | 0 | 1 | 0 | 2 | 0 | $120.50 | $15.06 |"
        in md
    )
    assert "47 reachable lead(s) still marked `new`" in md
    assert "5550100199" not in md
    assert "123456789" not in md


def test_unparsed_metric_error_does_not_echo_the_cell() -> None:
    weekly = _sample_weekly()
    weekly[0]["leads"] = "not-a-number"
    with pytest.raises(ValueError, match="metric is not a number") as exc:
        render_digest(weekly, _sample_sla(), generated_at="2026-12-14T15:50:00Z")
    assert "not-a-number" not in str(exc.value)


def test_rejects_name_only_date_field_without_echoing_it() -> None:
    sla = _sample_sla()
    sla[0]["checked_at"] = "Jane Doe"
    with pytest.raises(ValueError, match="must be a date or timestamp") as exc:
        render_digest(_sample_weekly(), sla, generated_at="2026-12-14T15:50:00Z")
    assert "Jane Doe" not in str(exc.value)

    weekly = _sample_weekly()
    weekly[0]["week_start_mt"] = {"note": "Jane Doe"}
    with pytest.raises(ValueError, match="must be a date or timestamp") as nested:
        render_digest(weekly, _sample_sla(), generated_at="2026-12-14T15:50:00Z")
    assert "Jane Doe" not in str(nested.value)


def test_name_only_free_text_column_is_not_rendered() -> None:
    weekly = _sample_weekly()
    weekly[0]["comments"] = "Jane Doe"
    md = render_digest(weekly, _sample_sla(), generated_at="2026-12-14T15:50:00Z")
    assert "Jane Doe" not in md


def test_accepts_bigquery_timestamp_shapes() -> None:
    sla = _sample_sla()
    sla[0]["checked_at"] = "2026-12-14 13:45:08.123456"
    md = render_digest(_sample_weekly(), sla, generated_at="2026-12-14T15:50:00Z")
    assert "`2026-12-14 13:45:08.123456`" in md


def test_bq_selects_explicit_columns_without_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def fake_check_output(cmd, **kwargs):
        assert isinstance(cmd, list)
        assert kwargs.get("shell") in (None, False)
        calls.append(cmd)
        return "[]"

    monkeypatch.setattr(
        "ops.kpi_digest.render_weekly_kpi_digest.subprocess.check_output",
        fake_check_output,
    )
    weekly, sla = fetch_from_bigquery(
        billing_project="tho-ai-agent",
        source_project="tho-ai-agent",
        dataset="tho_analytics",
        weeks=8,
        sla_limit=7,
    )
    assert weekly == []
    assert sla == []
    assert len(calls) == 2
    sqls = [cmd[-1] for cmd in calls]
    assert all(isinstance(cmd, list) and cmd[0] == "bq" and cmd[1] == "query" for cmd in calls)
    assert all("SELECT *" not in sql for sql in sqls)
    assert any("v_kpi_weekly" in sql and "week_start_mt" in sql for sql in sqls)
    assert any("lead_sla_daily" in sql and "checked_at" in sql for sql in sqls)
    assert all("email" not in sql.lower() for sql in sqls)


def test_bq_rejects_identifier_injection_before_subprocess(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*_args, **_kwargs):
        raise AssertionError("bq should not be invoked")

    monkeypatch.setattr(
        "ops.kpi_digest.render_weekly_kpi_digest.subprocess.check_output",
        fail,
    )
    with pytest.raises(ValueError, match="Invalid"):
        fetch_from_bigquery(
            billing_project="tho-ai-agent`; DROP TABLE leads",
            source_project="tho-ai-agent",
            dataset="tho_analytics",
            weeks=1,
            sla_limit=1,
        )
