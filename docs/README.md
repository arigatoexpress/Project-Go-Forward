# THO App — Documentation Index

This folder holds the canonical documentation for the Project-Go-Forward / THO App codebase.

## Read in this order

Start with [CLIENT_HANDOFF_ACCEPTANCE.md](CLIENT_HANDOFF_ACCEPTANCE.md) for the
remaining client ownership and workflow checks. [CLIENT_WALKTHROUGH.md](CLIENT_WALKTHROUGH.md)
is the staff guide. A dated readiness report does not prove current service health
or client acceptance.

**Staff (non-technical):** start at [team/README.md](team/README.md) for plain-language
guides such as staff sign-in and adding home photos.

**Current live status:** see [../SYSTEM_STATUS.md](../SYSTEM_STATUS.md) for where to check it.

1. [SHOWCASE.md](SHOWCASE.md) — Live demo path, verified URLs, audience-specific surfaces, and screenshot safety notes.
2. [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md) — Read-only smoke checks, local gates, admin-token handling, and Cloud Run rollback path.
3. [PIN_ROTATION_RUNBOOK.md](PIN_ROTATION_RUNBOOK.md) — Operator-only admin PIN hash rotation without exposing the PIN, token, or hash.
4. [ARCHITECTURE.md](ARCHITECTURE.md) — System overview, tech stack, cloud topology, deployment, repo layout, guardrails.
5. [DATA_MODEL.md](DATA_MODEL.md) — Firestore collections, entity fields, relationships, canonical IDs.
6. [WORKFLOWS.md](WORKFLOWS.md) — Business workflows with Mermaid diagrams (lead to funded, document generation, auth, CI/CD).
7. [SECURITY.md](SECURITY.md) — Auth model, secret hygiene, PII handling, least-privilege access matrix, delete-protection posture.
8. [INTEGRATION_NOTION.md](INTEGRATION_NOTION.md) — Integration plan for Etai's Notion workspace: division of responsibility, naming conventions, API contract, webhook flows, open decisions.
9. [API_REFERENCE.md](API_REFERENCE.md) — Generated endpoint reference from the app's OpenAPI schema (regenerate: `python scripts/generate_api_reference.py`).

## Operator runbooks

- [RELEASE-CHECKLIST.md](RELEASE-CHECKLIST.md) — after a green Deploy, promote the 0% candidate and verify https://www.texashomeoutlet.com
- [RUNBOOK.md](RUNBOOK.md) — incidents, rollback, operator safety, open flips
- [DATA_RETENTION_PURGE.md](DATA_RETENTION_PURGE.md) — manual retention purge; periods are proposed and the purge ships disabled
- [ON_CALL.md](ON_CALL.md) — severity, first-five-minutes, escalation
- [ZAP_BASELINE.md](ZAP_BASELINE.md) — weekly passive OWASP ZAP baseline of the public site (report only)
- [DNS_CUTOVER_RUNBOOK.md](DNS_CUTOVER_RUNBOOK.md) — completed 2026-06-14 cutover; rollback / re-cutover reference
- [runbooks/dns-rollback.md](runbooks/dns-rollback.md) — two-record DNS revert (owner / Mark only)
- [runbooks/leads-bigquery-sync.md](runbooks/leads-bigquery-sync.md) — daily leads → BigQuery job
- [RUNBOOK.md](RUNBOOK.md) (Document Center synthetic) — daily fake Full New Home packet; no sends and no production writes
- [resend_dns_records.md](resend_dns_records.md) — Resend DNS; confirm verified state in the dashboard
- [INTEGRATION_GCP_ACTIVATION.md](INTEGRATION_GCP_ACTIVATION.md) — inventory unfreeze + Notion bridge (gated)
- [THO_INVENTORY_CATALOG_OPERATIONS.md](THO_INVENTORY_CATALOG_OPERATIONS.md) — current inventory / catalog operations
- [INVENTORY_SYNC_ACTION_PLAN.md](INVENTORY_SYNC_ACTION_PLAN.md) — stale (Feb 2026); do not run `--force`

## Older docs

The following files exist in the repo root and are superseded by this folder. Do not treat as authoritative:

- `INTEGRATION_GUIDE.md` — describes Firestore as living in `sapphire-479610`. That was never true in production; Firestore is in `tho-ai-agent`. Replaced by ARCHITECTURE.md + INTEGRATION_NOTION.md.
- `AGENT_GUIDE.md`, `MIGRATION_PLAN.md`, `IMPROVEMENTS.md` — historical. Check git blame before relying on them.
- `CLAUDE.md` (repo root) — operational guardrails for AI coding agents. Still current; read alongside ARCHITECTURE.md.
