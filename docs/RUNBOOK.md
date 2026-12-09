# Incident Runbook — Project Go Forward (Texas Home Outlet)

Production: `https://www.texashomeoutlet.com` · Cloud Run service `project-go-forward`,
project `tho-ai-agent`, region `us-central1`. The legacy `tho.sapphirealpha.xyz`
origin is not the canonical storefront.

## Release and approval flow

1. Use a branch and PR; observe every applicable check finish green before merging.
   PR merges are authorized under the standing operator policy; direct pushes to
   `main` are not.
2. The `main` workflow builds and verifies a candidate using
   `--no-traffic --tag=candidate`. A successful workflow does not move production
   traffic. Verify the exact final main run before promotion; newer main runs
   may cancel earlier candidate pipelines, so canceled or superseded runs are
   not release evidence.
3. Before promotion, resolve the candidate tag URL and exact revision, verify its
   `/healthz/` version against the intended commit, and review its smoke results.
   Record the currently serving revision and traffic allocation as rollback
   evidence. Include the exact rollback revision and failure conditions in the
   promotion approval. Obtain explicit operator approval for the exact traffic
   change, then verify the canonical storefront's serving commit and affected
   behavior. The plain-language steps, the `update-traffic` commands, the
   post-promote checks on https://www.texashomeoutlet.com (`/healthz/`,
   `/readyz`, key pages, and the `/ad-studio` shell), and the candidate-host
   HTTP 308 redirect are in [RELEASE-CHECKLIST.md](RELEASE-CHECKLIST.md).

Direct production deploys, traffic changes (including rollback), DNS changes,
secret rotations, and outward messages require explicit operator approval.
Read-only inspection and preparation may proceed before that approval.
Approval persists within its stated scope: an already authorized rollback plan
may execute when its approved failure conditions occur without a second
confirmation. Obtain approval if the required action falls outside that plan.

Related: [RELEASE-CHECKLIST.md](RELEASE-CHECKLIST.md) ·
[dns-rollback.md](runbooks/dns-rollback.md) ·
[leads-bigquery-sync.md](runbooks/leads-bigquery-sync.md) ·
[ON_CALL.md](ON_CALL.md).

## Document Center synthetic

A daily GitHub Actions job (`.github/workflows/doccenter-synthetic.yml`) builds
one fake Full New Home deal and generates the `full_closing_new` packet. The
buyer is **Test Synthetic**, the SSN is the all-zero test value `000-00-0000`,
and the address is `100 Synthetic Lane, Notown, TX`. Placeholder markers such
as "sample" or a serial of `12345678` still fail the document pre-check; this
fixture is built to pass that gate.

The check covers deal intake (`Deal` + `validate_for_documents`), form fill
(`to_document_data`), the document pre-check (required fields and placeholder
gate), and packet generation. It asserts every form in the resolved Full New
Home set is produced, each PDF parses, key fields are filled, and the merged
page count matches the parts. Used-home-only forms and duplicate editions stay
out of this new-home packet.

It does not send email or SMS, call DocuSeal, or write Firestore, Cloud
Storage, Drive, or Secret Manager. It reuses the pytest isolation switches
(`THO_DISABLE_GCS_UPLOADS`, `THO_DISABLE_DRIVE_MIRRORING`,
`FIRESTORE_EMULATOR_HOST=localhost`) and refuses to start when the process is
on Cloud Run or a project id is `tho-ai-agent` or `sapphire-479610`. Generated
PDFs contain only that fake deal and are deleted at the end of the run. The
workflow does not upload them.

```bash
python scripts/doccenter_synthetic.py
python -m pytest tests/test_doccenter_synthetic.py -q
```

Stdout is one JSON line: `check_name=doccenter_synthetic`, `status` PASS or
FAIL, `duration_seconds`, `forms_checked`, and `failure_reason`. The scheduled
job runs at 13:30 UTC (6:30 AM MST, 7:30 AM MDT). A failure is in the job log
and the Actions job summary.

BigQuery `tho_logwatch` is not wired. This repo writes leads to `tho_analytics`
from a Cloud Run job, not from Actions, and no Actions credential can insert
into `tho_logwatch`. The workflow has a dispatch input `bigquery_logwatch`
that defaults off and exits without writing if turned on. To enable it the
owner would need a `tho_logwatch` dataset and table, a service account limited
to that table, Workload Identity Federation for GitHub Actions, and a reviewed
change to this workflow. Do not add a JSON key.

## Operator safety

> **Owner-gated.** Read-only inspection is fine. Do not apply these commands
> without explicit owner approval. A merge to `main` auto-deploys a no-traffic
> candidate; this box is about live service mutations.

1. **Always pass `--project tho-ai-agent`.** A local `gcloud` default may be
   another project. Every `gcloud run` / Secret Manager / Scheduler command
   for this service must include `--project tho-ai-agent`.
2. **Use `--update-env-vars` / `--update-secrets` only. Never `--set-env-vars`
   or `--set-secrets`.** `--set-*` replaces the whole map and would drop
   out-of-band `WEBAUTHN_*` vars on the live service.
3. **Email kill-switch (no code change):**
   ```bash
   gcloud run services update project-go-forward --project tho-ai-agent \
     --region us-central1 --remove-secrets RESEND_API_KEY
   ```
   Sends revert to dry-run. Re-attach with `--update-secrets` after owner
   approval; do not use `--set-secrets`.
4. **Resend key rotation (owner):** add a new Secret Manager version → confirm
   the domain is verified in the Resend dashboard → ship a new revision that
   binds the updated secret → one internal test send → watch logs for
   `welcome_email_failed` / `owner_notify_failed`. Do not record secret
   version numbers in this public repo.

## Open operator flips

Both are owner-gated. Do not apply from a PR merge. Verify live behavior
before changing anything.

| Flip | Intent | Verify first | Gate |
|---|---|---|---|
| `OG_IMAGE_URL=/og-card.png` | Pin the shipped social-share card | Confirm `/og-card.png` returns 200 on the canonical host | owner |
| Apex duplicate-200 vs apex→www 301 | Pick one canonical apex behavior | `curl -sI https://texashomeoutlet.com` (and the `www` URL) before changing DNS or Cloud Run | owner |

## 1. Quick health checks

```bash
curl -s https://www.texashomeoutlet.com/healthz/        # {"status":"ok","version":"<git sha>"}
curl -sI https://www.texashomeoutlet.com/ | head -1     # HTTP 200 (HEAD supported)
```

`version` identifies the serving commit. Compare it with the approved serving
revision, not automatically with the newest `origin/main`: main may contain a
verified candidate that has not been promoted. Probe the candidate tag URL
separately when checking candidate code.

## 2. Rollback (the most important section)

When a promoted revision causes an outage, use the recorded last known-good
revision. If the existing promotion approval includes that rollback revision and
the observed failure conditions, execute the approved plan without another
confirmation. Otherwise obtain explicit operator approval before changing
traffic. The commands below must stay within the approved scope.

```bash
# 1. List revisions, newest first; pick the last known-good one
gcloud run revisions list --service project-go-forward \
  --region us-central1 --project tho-ai-agent

# 2. Within the approved rollback plan, point traffic at the exact known-good revision
gcloud run services update-traffic project-go-forward \
  --region us-central1 --project tho-ai-agent \
  --to-revisions <GOOD_REVISION>=100

# 3. Verify
curl -s https://www.texashomeoutlet.com/healthz/   # version should be the approved rollback SHA
```

Keep traffic pinned to that explicit revision. Fix forward through a verified PR,
then review and approve the new candidate's exact revision before promotion.
Do not use `--to-latest`, which can select an unreviewed candidate. Never bypass
branch protection to hot-push a fix to `main`.

## 3. "Site down" triage tree

1. **`/healthz/` times out or 5xx**
   - `gcloud run services describe project-go-forward --region us-central1 --project tho-ai-agent`
     → check `Ready` condition and the serving revision.
   - `gcloud run revisions logs read <REVISION> --project tho-ai-agent` (or Cloud
     Console → Cloud Run → Logs) → look for startup tracebacks.
   - Startup crash after a deploy → **rollback (section 2)**.
2. **`/healthz/` OK but pages hang or load forever**
   - Known failure mode: a hanging Firestore/gRPC call inside an async endpoint
     can wedge an instance's event loop (observed 2026-06-10 in local testing —
     `/api/appointments/slots` with an unreachable Firestore stalled ALL
     subsequent requests on that instance). Cloud Run health probes will recycle
     wedged instances, but sustained Firestore degradation = sustained outage.
   - Check Firestore status: https://status.cloud.google.com/ and the service
     logs for `DeadlineExceeded` / `UNAVAILABLE`.
   - Mitigation: increase min instances temporarily; the static SPA + healthz
     remain serveable; Firestore-backed features (CRM, appointments, chat
     memory) are degraded until Firestore recovers.
3. **Pages load but inventory/data missing**
   - Inventory falls back: Firestore → JSON files → sample data. Check logs for
     which tier is active.
4. **Partner API returns 503 "API key auth not configured"**
   - Intentional fail-closed: the running revision has no `THO_API_KEY` /
     `THO_API_KEY_*` env var. Re-attach the secret:
     ```bash
     gcloud run services update project-go-forward --region us-central1 \
       --project tho-ai-agent --update-secrets=THO_API_KEY=tho-api-key:latest
     ```
5. **Admin login broken (PIN rejected for everyone)**
   - `ADMIN_PIN_HASH` secret missing/rotated incorrectly. See
     `docs/PIN_ROTATION_RUNBOOK.md` (includes rollback to the previous secret
     version). Note: rotating the PIN invalidates all admin sessions by design.
6. **Candidate pipeline failed, or merged changes are not visible in production**
   - Check the exact main Actions run: the `test` job gates `build-and-deploy`.
     Diagnose whether a failure is in source, infrastructure, or credentials;
     a failed check alone does not establish a bad commit. Fix or revert source
     regressions through a PR.
   - If the candidate passes but the storefront still serves the previous
     approved commit, check the traffic allocation. This is expected until an
     approved promotion, not evidence that the deployment failed.
   - `workflow_dispatch` on `deploy.yml` can rebuild a candidate without a new
     commit; it does not promote that candidate.

## 4. Secret rotation

| Secret | Where | Procedure |
|---|---|---|
| `ADMIN_PIN_HASH` | Secret Manager `admin-pin-hash` | `docs/PIN_ROTATION_RUNBOOK.md` |
| `ADMIN_SESSION_SECRET` | Secret Manager | add independent ≥32-byte version (not PIN hash/legacy derivation), redeploy (invalidates sessions) |
| `THO_API_KEY` / `THO_API_KEY_<PARTNER>` | Secret Manager | add new version, `--update-secrets`, notify partner; per-partner vars allow revoking one partner without rotating the rest |
| Resend / DocuSeal tokens | Secret Manager | rotate at provider, add new secret version, redeploy |

After an approved rotation, check `/healthz/` for liveness and verify the affected
flow. Email delivery requires a separately approved test send; a secret binding
or liveness response alone does not prove delivery.

## 5. Escalation / ownership

- Operator: Ari (`arigatoexpress`) — repo admin, GCP owner.
- Client-facing: treat any customer-visible outage during business hours
  (Mon-Fri 9:00 AM - 6:00 PM, Sat 10:00 AM - 3:00 PM, Sun Closed, Central Time) as P1; the storefront is the business.
- Post-incident: record the timeline, root cause, serving revision, and rollback
  evidence. Fix or revert the source through a PR; keep production traffic pinned
  until the replacement candidate is verified and its promotion approved.
