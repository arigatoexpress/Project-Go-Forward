#!/usr/bin/env python3
"""Render a PII-free Weekly THO KPI & Lead SLA digest (COD-250).

Reads only aggregate counts and timings from ``tho_analytics.v_kpi_weekly`` and
``tho_analytics.lead_sla_daily`` (or an offline JSON fixture). Never reads raw
lead names, emails, phones, or SSNs, never sends emails/messages, and never
mutates BigQuery or Firestore.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_PII_KEYS = frozenset(
    {
        "address",
        "buyer_email",
        "buyer_name",
        "buyer_phone",
        "buyer_ssn",
        "client_ip",
        "co_buyer_name",
        "co_buyer_ssn",
        "email",
        "first_contacted_by",
        "message",
        "name",
        "notes",
        "phone",
        "ssn",
        "status_changed_by",
    }
)

_REQUIRED_WEEKLY_KEYS = frozenset(
    {
        "week_start_mt",
        "leads",
        "leads_contacted",
        "leads_uncontacted",
    }
)

_REQUIRED_SLA_KEYS = frozenset(
    {
        "checked_at",
        "waiting_over_2h",
        "waiting_over_24h",
        "unassigned_waiting",
        "oldest_wait_hours",
        "mirror_age_hours",
    }
)

_BQ_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_STALE_MIRROR_HOURS = 30


def _validate_identifier(value: str, *, label: str) -> str:
    if not _BQ_IDENTIFIER_RE.fullmatch(value):
        raise ValueError(f"Invalid {label}: {value!r}")
    return value


def _reject_pii(rows: list[dict[str, Any]], *, source: str) -> None:
    for idx, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError(f"{source}[{idx}] must be an object")
        lowered = {str(k).strip().lower() for k in row}
        leaked = sorted(_PII_KEYS & lowered)
        if leaked:
            raise ValueError(f"Refusing {source}[{idx}]: forbidden PII key(s) {leaked}")


def _to_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if not text:
        return None
    return int(float(text))


def _to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    return float(text)


def _fmt_int(value: Any) -> str:
    parsed = _to_int(value)
    return "—" if parsed is None else str(parsed)


def _fmt_float(value: Any, *, suffix: str = "") -> str:
    parsed = _to_float(value)
    return "—" if parsed is None else f"{parsed:.1f}{suffix}"


def _fmt_pct_share(value: Any) -> str:
    parsed = _to_float(value)
    return "—" if parsed is None else f"{parsed * 100:.1f}%"


def _fmt_usd(value: Any) -> str:
    parsed = _to_float(value)
    return "—" if parsed is None else f"${parsed:,.2f}"


def render_digest(
    weekly_rows: list[dict[str, Any]],
    sla_rows: list[dict[str, Any]],
    *,
    generated_at: str,
) -> str:
    """Render deterministic, PII-free Weekly KPI + Lead SLA Markdown."""
    if not isinstance(weekly_rows, list) or not weekly_rows:
        raise ValueError("Refusing to render digest: weekly_rows must be non-empty")
    if not isinstance(sla_rows, list):
        raise ValueError("sla_rows must be a list")

    _reject_pii(weekly_rows, source="weekly_rows")
    _reject_pii(sla_rows, source="sla_rows")

    for idx, row in enumerate(weekly_rows):
        missing = sorted(_REQUIRED_WEEKLY_KEYS - set(row))
        if missing:
            raise ValueError(f"weekly_rows[{idx}] missing required keys: {missing}")

    for idx, row in enumerate(sla_rows):
        missing = sorted(_REQUIRED_SLA_KEYS - set(row))
        if missing:
            raise ValueError(f"sla_rows[{idx}] missing required keys: {missing}")

    ordered_weekly = sorted(
        weekly_rows,
        key=lambda r: str(r.get("week_start_mt") or ""),
        reverse=True,
    )

    lines: list[str] = [
        "# Texas Home Outlet — Weekly KPI & Lead SLA Digest (COD-250)",
        "",
        f"> **READ-ONLY / PII-FREE SNAPSHOT** — Generated: `{generated_at}`",
        "> Sources: `tho_analytics.v_kpi_weekly` & `tho_analytics.lead_sla_daily`",
        "> Missing or unconfigured metrics render as `—` (`NULL`), never `0`.",
        "",
        "## 1. Lead Response SLA Watch (Latest Snapshot)",
        "",
    ]

    caveats: list[str] = []
    if not sla_rows:
        lines.append("- **Status:** `UNKNOWN` — no `lead_sla_daily` rows supplied.")
        caveats.append("Lead SLA status is UNKNOWN (no `lead_sla_daily` snapshots available).")
    else:
        latest_sla = max(sla_rows, key=lambda r: str(r.get("checked_at") or ""))
        over_2h = _to_int(latest_sla.get("waiting_over_2h"))
        over_24h = _to_int(latest_sla.get("waiting_over_24h"))
        unassigned = _to_int(latest_sla.get("unassigned_waiting"))
        oldest_h = _to_int(latest_sla.get("oldest_wait_hours"))
        mirror_age = _to_int(latest_sla.get("mirror_age_hours"))

        if mirror_age is None or mirror_age > _STALE_MIRROR_HOURS:
            sla_state = "UNKNOWN (STALE_MIRROR)"
            caveats.append(
                f"Lead mirror age is {_fmt_int(mirror_age)}h (> {_STALE_MIRROR_HOURS}h); "
                "SLA watch cannot certify new leads."
            )
        elif over_2h is None:
            sla_state = "UNKNOWN"
        elif over_2h > 0:
            sla_state = "LEAD_SLA_BREACH"
            caveats.append(
                f"{over_2h} reachable lead(s) still marked `new` with no first contact after 2h "
                f"({over_24h} >24h; oldest {oldest_h}h)."
            )
        else:
            sla_state = "OK"

        lines.extend(
            [
                "| Checked At (UTC) | State | Waiting >2h | Waiting >24h | Unassigned | Oldest Wait | Mirror Age |",
                "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
                f"| `{latest_sla.get('checked_at')}` | `{sla_state}` | "
                f"{_fmt_int(over_2h)} | {_fmt_int(over_24h)} | {_fmt_int(unassigned)} | "
                f"{_fmt_int(oldest_h)}h | {_fmt_int(mirror_age)}h |",
            ]
        )

    lines.extend(
        [
            "",
            "## 2. Weekly Funnel & First-Contact KPIs (`America/Denver` Weeks)",
            "",
            "| Week Start | Leads | Contacted | Uncontacted | p50 Wait (min) | p90 Wait (min) | <=15m | Appts | Callbacks | Qualified | Contracts | Paid/Tagged | Ad Cost | CPL |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )

    zero_contact_weeks = 0
    null_contracts_only = True
    null_ad_cost_only = True
    for row in ordered_weekly:
        leads = _to_int(row.get("leads"))
        contacted = _to_int(row.get("leads_contacted"))
        if leads and contacted == 0:
            zero_contact_weeks += 1
        if _to_int(row.get("contracts")) is not None:
            null_contracts_only = False
        if _to_float(row.get("ad_cost_usd")) is not None:
            null_ad_cost_only = False

        lines.append(
            f"| `{row.get('week_start_mt')}` | "
            f"{_fmt_int(leads)} | "
            f"{_fmt_int(contacted)} | "
            f"{_fmt_int(row.get('leads_uncontacted'))} | "
            f"{_fmt_float(row.get('first_contact_min_p50'))} | "
            f"{_fmt_float(row.get('first_contact_min_p90'))} | "
            f"{_fmt_pct_share(row.get('share_contacted_within_15m'))} | "
            f"{_fmt_int(row.get('appointments_requested'))} | "
            f"{_fmt_int(row.get('callbacks_requested'))} | "
            f"{_fmt_int(row.get('qualified_leads'))} | "
            f"{_fmt_int(row.get('contracts'))} | "
            f"{_fmt_int(row.get('paid_or_tagged_leads'))} | "
            f"{_fmt_usd(row.get('ad_cost_usd'))} | "
            f"{_fmt_usd(row.get('ad_cost_per_lead_usd'))} |"
        )

    if zero_contact_weeks:
        caveats.append(
            f"{zero_contact_weeks} displayed week(s) have leads > 0 with 0 logged first contacts "
            "(verify staff usage of `/staff` -> Answer a lead)."
        )
    if null_contracts_only:
        caveats.append("`contracts` is `NULL` (`—`) — Document Center contract join is pending.")
    if null_ad_cost_only:
        caveats.append(
            "`ad_cost_usd` and `ad_cost_per_lead_usd` are `NULL` (`—`) — no paid Ads spend active."
        )

    lines.extend(["", "## 3. Data Quality & Caveats", ""])
    if caveats:
        lines.extend(f"- {item}" for item in caveats)
    else:
        lines.append("- None.")
    lines.append("")
    return "\n".join(lines)


def _run_bq_json(sql: str, *, billing_project: str) -> list[dict[str, Any]]:
    cmd = [
        "bq",
        "query",
        "--use_legacy_sql=false",
        "--format=json",
        f"--project_id={billing_project}",
        "--label",
        "datacloud:antigravity",
        sql,
    ]
    out = subprocess.check_output(cmd, text=True)
    data = json.loads(out or "[]")
    if not isinstance(data, list):
        raise ValueError("Unexpected BigQuery JSON output shape")
    return data


def fetch_from_bigquery(
    *,
    billing_project: str,
    source_project: str,
    dataset: str,
    weeks: int,
    sla_limit: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Query aggregate-only weekly KPI and Lead SLA tables via `bq` CLI."""
    bp = _validate_identifier(billing_project, label="billing_project")
    sp = _validate_identifier(source_project, label="source_project")
    ds = _validate_identifier(dataset, label="dataset")
    if weeks < 1 or weeks > 104:
        raise ValueError("weeks must be between 1 and 104")
    if sla_limit < 1 or sla_limit > 90:
        raise ValueError("sla_limit must be between 1 and 90")

    weekly_sql = (
        f"SELECT * FROM `{sp}.{ds}.v_kpi_weekly` " f"ORDER BY week_start_mt DESC LIMIT {int(weeks)}"
    )
    sla_sql = (
        f"SELECT * FROM `{sp}.{ds}.lead_sla_daily` "
        f"ORDER BY checked_at DESC LIMIT {int(sla_limit)}"
    )
    return _run_bq_json(weekly_sql, billing_project=bp), _run_bq_json(sla_sql, billing_project=bp)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--fixture", type=Path, help="Offline JSON file with weekly and sla arrays.")
    src.add_argument("--from-bq", action="store_true", help="Read aggregate views from BigQuery.")
    parser.add_argument("--billing-project", default="tho-ai-agent")
    parser.add_argument("--source-project", default="tho-ai-agent")
    parser.add_argument("--dataset", default="tho_analytics")
    parser.add_argument("--weeks", type=int, default=8)
    parser.add_argument("--sla-limit", type=int, default=7)
    parser.add_argument("--output", type=Path, default=None, help="Optional Markdown file output.")
    args = parser.parse_args(argv)

    if args.fixture:
        payload = json.loads(args.fixture.read_text(encoding="utf-8"))
        weekly_rows = payload.get("weekly") or []
        sla_rows = payload.get("sla") or []
        generated_at = str(
            payload.get("generated_at") or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        )
    else:
        weekly_rows, sla_rows = fetch_from_bigquery(
            billing_project=args.billing_project,
            source_project=args.source_project,
            dataset=args.dataset,
            weeks=args.weeks,
            sla_limit=args.sla_limit,
        )
        generated_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    digest = render_digest(weekly_rows, sla_rows, generated_at=generated_at)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(digest, encoding="utf-8")
    else:
        print(digest, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
