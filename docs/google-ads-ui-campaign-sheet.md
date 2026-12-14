# Google Ads UI Campaign Build Sheet — Huffman Search Draft (COD-246)

> **PAUSED / ZERO-SPEND DRAFT — DO NOT ENABLE SPEND.**
> Generated deterministically from [`config/google_ads_launch_draft.json`](../config/google_ads_launch_draft.json).
> Contract SHA-256: `6c3a726ae4f62e4d7ca7f29e6bdbea11d68279ee6503d907612f9e8dcbe2173b`
> Regenerate: `python3 scripts/render_google_ads_campaign_sheet.py --write`
> Drift check: `python3 scripts/render_google_ads_campaign_sheet.py --check`

---

## 1. Campaign Settings (Create as `PAUSED`)

| Setting | Value |
| --- | --- |
| Deployment key | `tho-search-high-intent-huffman-v1` (API `v25`, mode `VALIDATE_ONLY`) |
| Campaign name | `THO | Search | High Intent | Huffman | Draft` |
| Initial status | `PAUSED` (`spend_authorized=false`, `activation_gate.approved=false`) |
| Channel / Type | `SEARCH` |
| Currency | `USD` |
| Average daily budget | `$5` / day |
| Google max single-day charge | `$10` (2x daily cap) |
| Monthly charge limit | `$152` (30.4x daily cap) |
| Bidding strategy | `MAXIMIZE_CLICKS` |
| Max CPC bid limit | `$5` |
| Google Search | `True` |
| Search Partners | `False` (keep OFF) |
| Display Network | `False` (keep OFF) |

---

## 2. Location & Special Ad Category (Housing Policy Compliance)

| Rule / Field | Required Setting |
| --- | --- |
| Geo targeting type | `RADIUS` — **50 miles** around `10685 FM 1960 East, Huffman, TX` (`30.018056, -95.115729`) |
| Location option | **Presence only** (`presence_only=true`) — people in or regularly in targeted area |
| ZIP / postal code targeting | **Prohibited** (`postal_codes=[]`, `postal_code_targeting=false`) |
| Housing policy acknowledgement | Required in Google Ads UI (`acknowledged=false` until operator checks box) |
| Age / Gender / Parental status | All enabled (`age_enabled_all=true`, `gender_enabled_all=true`, `parental_status_enabled_all=true`) |
| Marital status / Demographic exclusions | Disabled / none (`marital_status_targeting=false`, `demographic_exclusions=[]`) |
| Customer Match / Audience targeting | Disabled / empty (`customer_match_targeting=false`, `audience_targeting=[]`) |

---

## 3. Tracking Template & Conversion Actions

- **Campaign URL options → Tracking template:**
  ```text
  {lpurl}?utm_source=google&utm_medium=cpc&utm_campaign=tho_search_high_intent_huffman&utm_content={creative}&utm_term={keyword}
  ```
- **Import hold (`google_ads_conversion_import_verified`):** Import GA4 key events before any activation; `provider_goal_operations_in_paused_create=false`.

| Conversion Action | Role |
| --- | --- |
| `schedule_appointment` | Primary |
| `generate_lead` | Secondary |

---

## 4. Campaign Negative Keywords (Copy-Paste Block)

```text
rent
rental
apartments
"section 8"
"mobile home park"
"trailer park"
"lot rent"
jobs
careers
salary
repair
parts
skirting
"moving service"
"transport service"
[rv]
```

| Negative Keyword | Match Type | UI Notation |
| --- | --- | --- |
| `rent` | `BROAD` | `rent` |
| `rental` | `BROAD` | `rental` |
| `apartments` | `BROAD` | `apartments` |
| `section 8` | `PHRASE` | `"section 8"` |
| `mobile home park` | `PHRASE` | `"mobile home park"` |
| `trailer park` | `PHRASE` | `"trailer park"` |
| `lot rent` | `PHRASE` | `"lot rent"` |
| `jobs` | `BROAD` | `jobs` |
| `careers` | `BROAD` | `careers` |
| `salary` | `BROAD` | `salary` |
| `repair` | `BROAD` | `repair` |
| `parts` | `BROAD` | `parts` |
| `skirting` | `BROAD` | `skirting` |
| `moving service` | `PHRASE` | `"moving service"` |
| `transport service` | `PHRASE` | `"transport service"` |
| `rv` | `EXACT` | `[rv]` |

---

## 5. Ad Groups, Keywords & Responsive Search Ads (All `PAUSED`)

### Ad Group 1: `Local Inventory` (`PAUSED`)

#### Keywords (Copy-Paste UI Format)

```text
[manufactured homes huffman tx]
"manufactured homes huffman tx"
[mobile homes for sale huffman tx]
"mobile homes for sale huffman tx"
"manufactured homes near me"
"mobile homes for sale near me"
[manufactured homes humble tx]
[manufactured homes conroe tx]
[manufactured homes baytown tx]
"single wide homes for sale"
"double wide homes for sale"
```

| Keyword | Match Type | UI Notation |
| --- | --- | --- |
| `manufactured homes huffman tx` | `EXACT` | `[manufactured homes huffman tx]` |
| `manufactured homes huffman tx` | `PHRASE` | `"manufactured homes huffman tx"` |
| `mobile homes for sale huffman tx` | `EXACT` | `[mobile homes for sale huffman tx]` |
| `mobile homes for sale huffman tx` | `PHRASE` | `"mobile homes for sale huffman tx"` |
| `manufactured homes near me` | `PHRASE` | `"manufactured homes near me"` |
| `mobile homes for sale near me` | `PHRASE` | `"mobile homes for sale near me"` |
| `manufactured homes humble tx` | `EXACT` | `[manufactured homes humble tx]` |
| `manufactured homes conroe tx` | `EXACT` | `[manufactured homes conroe tx]` |
| `manufactured homes baytown tx` | `EXACT` | `[manufactured homes baytown tx]` |
| `single wide homes for sale` | `PHRASE` | `"single wide homes for sale"` |
| `double wide homes for sale` | `PHRASE` | `"double wide homes for sale"` |

#### Responsive Search Ad (`PAUSED`)

- **Final URL:** `https://www.texashomeoutlet.com/inventory`
- **Display Path:** `/homes/huffman`

| # | Headline (<= 30 chars) | Length |
| --- | --- | --- |
| H1 | Texas Home Outlet | 17/30 |
| H2 | Manufactured Homes Huffman | 26/30 |
| H3 | Browse Homes With Prices | 24/30 |
| H4 | Single & Double Wide Homes | 26/30 |
| H5 | Floor Plans, Photos & Prices | 28/30 |
| H6 | Visit Our Huffman Showroom | 26/30 |
| H7 | Homes Near Humble & Conroe | 26/30 |
| H8 | Explore Home Models | 19/30 |
| H9 | Shop Manufactured Homes | 23/30 |
| H10 | Book a Showroom Visit | 21/30 |

| # | Description (<= 90 chars) | Length |
| --- | --- | --- |
| D1 | Browse manufactured home models with prices, photos and floor plans near Huffman. | 81/90 |
| D2 | Compare single- and double-wide homes, then schedule a visit to see your favorites. | 83/90 |
| D3 | Visit Texas Home Outlet in Huffman, serving Humble, Conroe, Baytown and nearby areas. | 85/90 |
| D4 | Review home details online, save favorites and request a showroom tour. | 71/90 |

### Ad Group 2: `Showroom Tours` (`PAUSED`)

#### Keywords (Copy-Paste UI Format)

```text
[manufactured home dealer near me]
"manufactured home dealer near me"
[manufactured home showroom]
"manufactured home showroom"
"tour manufactured homes"
[mobile home dealer huffman]
"manufactured home lot near me"
```

| Keyword | Match Type | UI Notation |
| --- | --- | --- |
| `manufactured home dealer near me` | `EXACT` | `[manufactured home dealer near me]` |
| `manufactured home dealer near me` | `PHRASE` | `"manufactured home dealer near me"` |
| `manufactured home showroom` | `EXACT` | `[manufactured home showroom]` |
| `manufactured home showroom` | `PHRASE` | `"manufactured home showroom"` |
| `tour manufactured homes` | `PHRASE` | `"tour manufactured homes"` |
| `mobile home dealer huffman` | `EXACT` | `[mobile home dealer huffman]` |
| `manufactured home lot near me` | `PHRASE` | `"manufactured home lot near me"` |

#### Responsive Search Ad (`PAUSED`)

- **Final URL:** `https://www.texashomeoutlet.com/appointments`
- **Display Path:** `/showroom/tour`

| # | Headline (<= 30 chars) | Length |
| --- | --- | --- |
| H1 | Tour Manufactured Homes | 23/30 |
| H2 | Book a Showroom Visit | 21/30 |
| H3 | Visit Texas Home Outlet | 23/30 |
| H4 | See Homes Near Huffman | 22/30 |
| H5 | Choose Your Tour Time | 21/30 |
| H6 | Open Monday Through Saturday | 28/30 |
| H7 | View Floor Plans First | 22/30 |
| H8 | Schedule Online Today | 21/30 |

| # | Description (<= 90 chars) | Length |
| --- | --- | --- |
| D1 | Pick an available time online and tour manufactured homes at our Huffman showroom. | 82/90 |
| D2 | Browse prices, photos and floor plans first, then schedule a visit that works for you. | 86/90 |
| D3 | Compare homes in person with help from the Texas Home Outlet team. Request a tour today. | 88/90 |
| D4 | Serving Huffman, Humble, Conroe, Baytown and nearby communities from our showroom. | 82/90 |

---

## 6. Stop-Loss Guardrails & Pre-Activation Gates

- **Action:** `PAUSE_CAMPAIGN` when `ANY` threshold triggers (`7`-day window):
  - Zero reachable leads after **`$75`** spend OR **`40`** clicks
  - Reachable-lead CPA **`> $100`** (with at least **`3`** reachable leads)

### Hard Pre-Launch Checks (`readiness.hard_checks`)

- [ ] `paused_create_approval_and_dispatch_controls_verified`
- [ ] `draft_validator_green`
- [ ] `dedicated_job_runtime_green`
- [ ] `google_ads_account_access_and_usd_green`
- [ ] `billing_and_account_serving_eligible`
- [ ] `housing_policy_acknowledged_in_google_ads`
- [ ] `landing_pages_live_canonical_and_lead_capable`
- [ ] `ga4_or_gtm_exactly_one_loader`
- [ ] `generate_lead_single_fire_verified`
- [ ] `schedule_appointment_single_fire_verified`
- [ ] `google_ads_conversion_import_verified`
- [ ] `no_duplicate_active_deployment`
- [ ] `stop_loss_scheduler_green`
- [ ] `budget_and_stop_loss_bound_to_passkey_approval`

### Advisory Checks (`readiness.advisory_checks`)

- [ ] `search_console_sitemap_accepted`
- [ ] `business_profile_link_verified`
- [ ] `business_profile_performance_api_ready`
