#!/usr/bin/env python3
"""Render and drift-check the zero-spend Google Ads UI campaign sheet (COD-246).

Pure, offline, deterministic renderer over ``config/google_ads_launch_draft.json``.
Never imports the Google Ads SDK, reads credentials, or makes network requests.
Refuses any contract that fails ``validate_draft`` or enables spend/serving.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.google_ads_launch_draft import (  # noqa: E402
    DEFAULT_DRAFT,
    contract_sha256,
    validate_draft,
)

DEFAULT_OUTPUT = ROOT / "docs" / "google-ads-ui-campaign-sheet.md"


def _format_keyword_ui(text: str, match_type: str) -> str:
    kind = str(match_type or "").upper()
    if kind == "EXACT":
        return f"[{text}]"
    if kind == "PHRASE":
        return f'"{text}"'
    return text


def _tracking_template(tracking: dict[str, Any]) -> str:
    params = [
        f"utm_source={tracking['utm_source']}",
        f"utm_medium={tracking['utm_medium']}",
        f"utm_campaign={tracking['utm_campaign']}",
        f"utm_content={tracking['utm_content']}",
        f"utm_term={tracking['utm_term']}",
    ]
    return "{lpurl}?" + "&".join(params)


def _assert_renderable(payload: dict[str, Any]) -> list[str]:
    """Fail closed before rendering if the launch contract is invalid or armed."""
    errors = validate_draft(payload)
    deployment = payload.get("deployment") or {}
    campaign = payload.get("campaign") or {}
    activation = payload.get("activation_gate") or {}

    if deployment.get("spend_authorized") is not False:
        errors.append("deployment.spend_authorized must remain false")
    if activation.get("approved") is not False:
        errors.append("activation_gate.approved must remain false")
    if campaign.get("status") != "PAUSED":
        errors.append("campaign.status must remain PAUSED")

    if errors:
        raise ValueError("Refusing to render invalid Google Ads contract: " + "; ".join(errors))
    return errors


def render_campaign_sheet(payload: dict[str, Any]) -> str:
    """Render deterministic Google Ads UI build instructions from a validated draft."""
    _assert_renderable(payload)

    digest = contract_sha256(payload)
    deployment = payload["deployment"]
    campaign = payload["campaign"]
    budget = campaign["budget"]
    bidding = campaign["bidding"]
    networks = campaign["networks"]
    geo = campaign["geo"]
    center = geo["center"]
    policy = campaign["housing_policy"]
    tracking = campaign["tracking"]
    conv = campaign["conversion_intent"]
    negatives = campaign["negative_keywords"]
    ad_groups = campaign["ad_groups"]
    stop_loss = payload["activation_gate"]["stop_loss"]
    readiness = payload["readiness"]

    lines: list[str] = [
        "# Google Ads UI Campaign Build Sheet — Huffman Search Draft (COD-246)",
        "",
        "> **PAUSED / ZERO-SPEND DRAFT — DO NOT ENABLE SPEND.**",
        "> Generated deterministically from [`config/google_ads_launch_draft.json`](../config/google_ads_launch_draft.json).",
        f"> Contract SHA-256: `{digest}`",
        "> Regenerate: `python3 scripts/render_google_ads_campaign_sheet.py --write`",
        "> Drift check: `python3 scripts/render_google_ads_campaign_sheet.py --check`",
        "",
        "---",
        "",
        "## 1. Campaign Settings (Create as `PAUSED`)",
        "",
        "| Setting | Value |",
        "| --- | --- |",
        f"| Deployment key | `{deployment['key']}` (API `{deployment['api_version']}`, mode `{payload['mode']}`) |",
        f"| Campaign name | `{campaign['name']}` |",
        f"| Initial status | `{campaign['status']}` (`spend_authorized=false`, `activation_gate.approved=false`) |",
        f"| Channel / Type | `{campaign['channel']}` |",
        f"| Currency | `{campaign['currency_code']}` |",
        f"| Average daily budget | `${budget['average_daily_usd']:g}` / day |",
        f"| Google max single-day charge | `${budget['max_single_day_charge_usd']:g}` (2x daily cap) |",
        f"| Monthly charge limit | `${budget['monthly_charge_limit_usd']:g}` (30.4x daily cap) |",
        f"| Bidding strategy | `{bidding['strategy']}` |",
        f"| Max CPC bid limit | `${bidding['max_cpc_usd']:g}` |",
        f"| Google Search | `{networks['google_search']}` |",
        f"| Search Partners | `{networks['search_partners']}` (keep OFF) |",
        f"| Display Network | `{networks['display']}` (keep OFF) |",
        "",
        "---",
        "",
        "## 2. Location & Special Ad Category (Housing Policy Compliance)",
        "",
        "| Rule / Field | Required Setting |",
        "| --- | --- |",
        f"| Geo targeting type | `{geo['type']}` — **{geo['radius_miles']:g} miles** around `{center['address']}, {center['city']}, {center['state']}` (`{center['latitude']}, {center['longitude']}`) |",
        f"| Location option | **Presence only** (`presence_only={str(geo['presence_only']).lower()}`) — people in or regularly in targeted area |",
        f"| ZIP / postal code targeting | **Prohibited** (`postal_codes=[]`, `postal_code_targeting={str(policy['postal_code_targeting']).lower()}`) |",
        f"| Housing policy acknowledgement | Required in Google Ads UI (`acknowledged={str(policy['acknowledged']).lower()}` until operator checks box) |",
        f"| Age / Gender / Parental status | All enabled (`age_enabled_all={str(policy['age_enabled_all']).lower()}`, `gender_enabled_all={str(policy['gender_enabled_all']).lower()}`, `parental_status_enabled_all={str(policy['parental_status_enabled_all']).lower()}`) |",
        f"| Marital status / Demographic exclusions | Disabled / none (`marital_status_targeting={str(policy['marital_status_targeting']).lower()}`, `demographic_exclusions=[]`) |",
        f"| Customer Match / Audience targeting | Disabled / empty (`customer_match_targeting={str(policy['customer_match_targeting']).lower()}`, `audience_targeting=[]`) |",
        "",
        "---",
        "",
        "## 3. Tracking Template & Conversion Actions",
        "",
        "- **Campaign URL options → Tracking template:**",
        "  ```text",
        f"  {_tracking_template(tracking)}",
        "  ```",
        f"- **Import hold (`{conv['activation_hold_check']}`):** Import GA4 key events before any activation; `provider_goal_operations_in_paused_create={str(conv['provider_goal_operations_in_paused_create']).lower()}`.",
        "",
        "| Conversion Action | Role |",
        "| --- | --- |",
    ]
    for ev in conv["events"]:
        role = "Primary" if ev["primary"] else "Secondary"
        lines.append(f"| `{ev['name']}` | {role} |")

    lines.extend(
        [
            "",
            "---",
            "",
            "## 4. Campaign Negative Keywords (Copy-Paste Block)",
            "",
            "```text",
            *[_format_keyword_ui(n["text"], n["match_type"]) for n in negatives],
            "```",
            "",
            "| Negative Keyword | Match Type | UI Notation |",
            "| --- | --- | --- |",
        ]
    )
    for n in negatives:
        lines.append(
            f"| `{n['text']}` | `{n['match_type']}` | `{_format_keyword_ui(n['text'], n['match_type'])}` |"
        )

    lines.extend(
        ["", "---", "", "## 5. Ad Groups, Keywords & Responsive Search Ads (All `PAUSED`)"]
    )
    for idx, ag in enumerate(ad_groups, 1):
        rsa = ag["responsive_search_ad"]
        lines.extend(
            [
                "",
                f"### Ad Group {idx}: `{ag['name']}` (`{ag['status']}`)",
                "",
                "#### Keywords (Copy-Paste UI Format)",
                "",
                "```text",
                *[_format_keyword_ui(k["text"], k["match_type"]) for k in ag["keywords"]],
                "```",
                "",
                "| Keyword | Match Type | UI Notation |",
                "| --- | --- | --- |",
            ]
        )
        for k in ag["keywords"]:
            lines.append(
                f"| `{k['text']}` | `{k['match_type']}` | `{_format_keyword_ui(k['text'], k['match_type'])}` |"
            )

        lines.extend(
            [
                "",
                f"#### Responsive Search Ad (`{rsa['status']}`)",
                "",
                f"- **Final URL:** `{rsa['final_url']}`",
                f"- **Display Path:** `/{rsa['path1']}/{rsa['path2']}`",
                "",
                "| # | Headline (<= 30 chars) | Length |",
                "| --- | --- | --- |",
            ]
        )
        for h_idx, h in enumerate(rsa["headlines"], 1):
            lines.append(f"| H{h_idx} | {h} | {len(h)}/30 |")

        lines.extend(
            [
                "",
                "| # | Description (<= 90 chars) | Length |",
                "| --- | --- | --- |",
            ]
        )
        for d_idx, desc in enumerate(rsa["descriptions"], 1):
            lines.append(f"| D{d_idx} | {desc} | {len(desc)}/90 |")

    lines.extend(
        [
            "",
            "---",
            "",
            "## 6. Stop-Loss Guardrails & Pre-Activation Gates",
            "",
            f"- **Action:** `{stop_loss['action']}` when `{stop_loss['decision_logic']}` threshold triggers (`{stop_loss['evaluation_window_days']:g}`-day window):",
            f"  - Zero reachable leads after **`${stop_loss['zero_reachable_leads_spend_usd']:g}`** spend OR **`{stop_loss['zero_reachable_leads_clicks']:g}`** clicks",
            f"  - Reachable-lead CPA **`> ${stop_loss['max_reachable_lead_cpa_usd']:g}`** (with at least **`{stop_loss['minimum_reachable_leads_for_cpa_rule']:g}`** reachable leads)",
            "",
            "### Hard Pre-Launch Checks (`readiness.hard_checks`)",
            "",
            *[f"- [ ] `{chk}`" for chk in readiness["hard_checks"]],
            "",
            "### Advisory Checks (`readiness.advisory_checks`)",
            "",
            *[f"- [ ] `{chk}`" for chk in readiness["advisory_checks"]],
            "",
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--draft", type=Path, default=DEFAULT_DRAFT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="Write the rendered Markdown sheet.")
    mode.add_argument(
        "--check",
        action="store_true",
        help="Fail non-zero if the checked-in sheet differs from the contract.",
    )
    args = parser.parse_args(argv)

    import json

    payload = json.loads(args.draft.read_text(encoding="utf-8"))
    rendered = render_campaign_sheet(payload)

    if args.write:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
        print(f"Wrote {args.output} (contract={contract_sha256(payload)})")
        return 0

    if args.check:
        if not args.output.is_file():
            print(f"DRIFT: missing {args.output}; run --write", file=sys.stderr)
            return 1
        current = args.output.read_text(encoding="utf-8")
        if current != rendered:
            print(
                f"DRIFT: {args.output} does not match {args.draft}; "
                "run: python3 scripts/render_google_ads_campaign_sheet.py --write",
                file=sys.stderr,
            )
            return 1
        print(f"OK: {args.output} matches contract {contract_sha256(payload)}")
        return 0

    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
