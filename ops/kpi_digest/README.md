# Weekly THO KPI & Lead SLA Digest (COD-250)

Read-only, PII-free weekly KPI summary rendered from `tho_analytics.v_kpi_weekly`
and `tho_analytics.lead_sla_daily`.

## Design guarantees

- **Zero PII:** Fails closed if any field, including a nested field, is named
  `name`, `email`, `phone`, `ssn`, `address`, `message`, `notes`, `client_ip`,
  or a staff attribution field, or if a value matches an email, phone, or SSN.
  `week_start_mt`, `checked_at`, and the generated timestamp must be dates or
  timestamps. The BigQuery read lists those aggregate columns explicitly.
- **No silent `NULL -> 0` coercion:** Unpopulated metrics (`contracts`, `ad_cost_usd`,
  `first_contact_min_p50` when uncontacted) render as `—`.
- **Three-state SLA & freshness check:** Marks mirror ages `> 30h` or empty SLA
  history as `UNKNOWN`, breaches (`waiting_over_2h > 0`) as `LEAD_SLA_BREACH`, and
  clean snapshots as `OK`.
- **No sends, no writes:** Prints Markdown to stdout (or `--output`).

## Usage

```bash
# Offline test fixture
python3 ops/kpi_digest/render_weekly_kpi_digest.py --fixture path/to/snapshot.json

# Read-only BigQuery query
python3 ops/kpi_digest/render_weekly_kpi_digest.py --from-bq --billing-project tho-ai-agent
```
