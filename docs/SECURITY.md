# THO App — Security & Principle of Least Privilege

## 1. Auth model

### Admin session (internal users)

- **Mechanism**: stateless HMAC-SHA256 JWT ([main.py:217](../main.py)–254).
- **Token**: a shared PIN session is 24 bytes = 8-byte big-endian uint64 expiry + 16-byte HMAC tag. Email sign-in is version 2 and embeds the staff address. The passkey router accepts that cookie and locks a new passkey to it. Owner passkey enrollment normally requires that owner’s passkey session. Until a passkey registered for the owner email on the current relying party has completed a passkey login, the same owner may register a new key from a fresh email-code session for that address, or from the backup PIN. That exception does not delete older keys, does not apply to staff addresses, and closes after the new key is used to sign in. WebAuthn attestation is still required. Cookie CSRF is still required. Revoking an owner key still requires the owner passkey session.
- **Secret derivation**: `HMAC-SHA256(ADMIN_SESSION_SECRET, "tho-pin-session-v2:" + ADMIN_PIN_HASH)` — needs the server-only session secret, and rotating either value revokes PIN sessions. `main.py` and `auth/routes.py` use this same key.
- **TTL**: staff PIN and email sessions last 30 days and slide forward on later visits (`ADMIN_TOKEN_TTL`, default 2592000 seconds). Blocking an email ends that email session on the next check. A shared PIN session has no email on it.
- **Header**: `X-Admin-Token`. `require_admin()` dependency on protected routes.
- **Revocation**: none (stateless). To invalidate all tokens, rotate `ADMIN_PIN_HASH`.

### External API (partners, integrations)

Scaffolding exists in worktree branches but is **not on `main`**. See [INTEGRATION_NOTION.md](INTEGRATION_NOTION.md) §4.

Two patterns drafted:

| Pattern | Env var | Header | Scope |
|-----|-----|-----|-----|
| `/api/v1/*` Bearer | `THO_API_KEY` | `Authorization: Bearer <key>` or `X-API-Key` | CRUD on customers/inventory/leads + webhooks + stats |
| `/api/v1/*` n8n-style | `N8N_API_TOKEN` | `Authorization: Bearer <token>` | automation workflows |

### Google Ads owner WebAuthn step-up

The inert Google Ads step-up evidence endpoints use one exact owner identity
set across both normal passkey login and the purpose-bound step-up:

- `THO_PASSKEY_OWNER_EMAILS` is the canonical comma-separated passkey owner
  allowlist. The legacy `THO_ADMIN_OWNER_EMAILS` alias is still unioned into
  that set when present, so it must not contain a divergent owner.
- `THO_GOOGLE_ADS_OWNER_EMAILS` must be present and exactly equal to that
  canonical set. A missing or divergent value fails step-up closed with 503;
  the staff-domain allowlist, PIN, email code, bearer token, and shared admin
  session never substitute for it.
- Each configured owner must retain at least one registered recovery
  credential. Revoking an owner credential requires the same owner's passkey
  session plus CSRF and cannot delete the final owner credential.
- Credential registration is create-only by credential id. A collision returns
  409 before any new session is issued and can never replace or transfer an
  existing owner's credential record.
- Every passkey usage write uses an exact transactional compare-and-set.
  Positive authenticator counters must increase; counterless authenticators may
  repeat zero only against the exact last-used timestamp, so stale or concurrent
  assertions cannot regress state or both win.
- Cloud Run requires an independently provisioned `ADMIN_SESSION_SECRET` and
  fails startup unless it is at least 32 UTF-8 bytes and differs from both the
  PIN hash and the legacy PIN-derived session value; production never derives
  owner-session signing authority from the shared PIN. Owner mutations require
  a strict cookie/header double-submit token even if bearer or admin-token
  headers are also present.

Step-up requires a fresh WebAuthn assertion with user verification, a one-time
nonce of at most five minutes, the checked-in deployment/hash/caps, and the
current fresh `PASSED` access-evidence record read by the server. The browser
cannot supply the evidence digest. This infrastructure records evidence only;
paused-create approval, dispatch, provider calls, activation, and spend remain
unavailable.

## 2. Secret hygiene — current state and plan

### Current (Cloud Run env)

| Secret | Storage | Status |
|-----|-----|-----|
| `PII_ENCRYPTION_KEY` | Secret Manager (`secretKeyRef`) | ✓ correct |
| `ADMIN_PIN_HASH` | Secret Manager (`admin-pin-hash`) | ✓ correct |
| `RESEND_API_KEY` | Secret Manager target: `resend-api-key` | ⚠️ referenced by the candidate deploy workflow; create the secret and grant the runtime service account `roles/secretmanager.secretAccessor` on that secret before merging, or the next candidate deploy fails |
| `N8N_API_TOKEN` | plaintext env | ⚠️ move to Secret Manager + rotate (exposed in prior tooling output) |
| `THO_API_KEY` | plaintext env | ⚠️ move to Secret Manager + rotate (exposed in prior tooling output) |
| `GOOGLE_APPLICATION_CREDENTIALS` | not used in Cloud Run (uses metadata server) | ✓ correct |

### Plan

1. Rotate `THO_API_KEY` and `N8N_API_TOKEN` — both have appeared in tool output / transcripts.
2. Create or update the Secret Manager records named `resend-api-key`, `n8n-api-token`, and `tho-api-key`.
3. Update Cloud Run service with `secretKeyRef` bindings.
4. Remove plaintext env vars.
5. Grant Cloud Run's runtime service account `roles/secretmanager.secretAccessor` per secret (not project-wide).

Done via:

```bash
# Example for one secret
echo -n "<new-key>" | gcloud secrets create tho-api-key --data-file=- --project=tho-ai-agent
gcloud run services update project-go-forward \
  --region=us-central1 --project=tho-ai-agent \
  --update-secrets=THO_API_KEY=tho-api-key:latest \
  --remove-env-vars=THO_API_KEY
```

## 3. PII handling

### Fields classified as PII

- Customer: `full_name`, `phone`, `email`
- Deal: `buyer_ssn`, `co_buyer_ssn`, `buyer_phone`, `co_buyer_phone`, `buyer_email`, `co_buyer_email`, `reference1_phone`, `reference2_phone`
- Any DOB or financial account numbers if added

### Guardrails in code

| Guardrail | Location | What it does |
|-----|-----|-----|
| `pii_guard.py` | `tools/pii_guard.py` | Strip PII from log statements and LLM prompts |
| `_strip_pii_from_deal` | `main.py` | Redact SSNs from Deal responses when not authorized |
| `_strip_ssn_from_customer` | `main.py` | Redact SSN from Customer responses |
| `form_extraction.py` filter | `tools/form_extraction.py` | Never ship SSN/income/DOB to Gemini |

### Field-level encryption

`PII_ENCRYPTION_KEY` (Secret Manager) powers symmetric encryption for the most sensitive fields at rest. Coverage of that key across the full Deal/Customer model should be audited — grep for usages.

> Status 2026-12-01 (COD-275): the secret `pii-encryption-key` exists in Secret Manager, but the live revision (`project-go-forward-00692-niw`) has no `PII_ENCRYPTION_KEY` env mapping and Secret Manager shows no read of it in 90 days. Do not rotate, disable or move it until the read-only audit in COD-275 shows what, if anything, is encrypted with it.

## 4. Transport security

- **HTTPS-only**: Cloud Run enforces TLS; HTTP redirects to HTTPS (301).
- **HSTS**: `max-age=63072000; includeSubDomains; preload` (two years). The preload token does not submit the domain to the HSTS preload list.
- **CSP**: `'self'` for scripts and styles (no `'unsafe-inline'`), Google Fonts stylesheets, Matterport `frame-src`, CDN images, `frame-ancestors 'none'`, `object-src 'none'`, `base-uri 'self'`, `form-action 'self'`. `upgrade-insecure-requests` on HTTPS and on Cloud Run.
- **X-Frame-Options**: `DENY` (no embedding).
- **X-Content-Type-Options**: `nosniff`.
- **X-XSS-Protection**: `0` (legacy auditor disabled).
- **Referrer-Policy**: `strict-origin-when-cross-origin`.
- **Permissions-Policy**: camera, microphone, geolocation, and other unused features disabled. First-party passkeys and `navigator.share` stay allowed.
- **Server disclosure**: uvicorn `server_header=False`. App responses drop `Server` and `X-Powered-By`.

## 5. Rate limiting

- Per-IP in-memory counter, default 60 RPM (`RATE_LIMIT_RPM`), plus slowapi's default.
- `/health` and `/healthz` exempt.
- Public contact, appointments, feedback, and appointment cancel: 10/minute.
- Unauthenticated ADK session create: 30/minute.
- Chat sends: 10/minute.
- 429 on exceed.
- Max request body: 1 MB (`MAX_REQUEST_BODY_BYTES`).

## 6. Principle of least privilege — access matrix

Who gets what, by role. Apply when provisioning any new access.

| Actor | GCP | Firestore | GitHub repo | Admin UI | Integration API | Secrets |
|-----|-----|-----|-----|-----|-----|-----|
| **Ari (owner)** | Owner on both projects | full | admin | full | full | read |
| **Celeste (founder)** | Project Viewer on `tho-ai-agent` | read via UI only | read (optional) | full (has PIN) | n/a | none |
| **Mark / Ben (partners)** | Project Viewer on `tho-ai-agent` | read via UI only | none | full (has PIN) | n/a | none |
| **Etai (Notion contractor)** | **none** | **none** | **none** | **none** | Bearer `THO_API_KEY` scoped to `/api/v1/*` | **none directly** — only the integration key |
| **Cloud Run runtime SA** | `tho-ai-agent` workload identity | read/write via metadata server | n/a | n/a | n/a | `secretAccessor` per secret |
| **GitHub Actions SA** | WIF principal | n/a (tests run against JSON fixtures) | n/a | n/a | n/a | no human-readable access |

### Etai's access in detail

What he **gets**:

1. A scoped `THO_API_KEY` (rotated, unique to him) — grants read+write on `/api/v1/customers`, `/api/v1/inventory`, `/api/v1/leads`, `/api/v1/stats`, `/api/v1/webhooks/notify`.
2. This documentation package (`docs/`), which tells him field names, entity shapes, ID conventions, integration points.
3. An invite to the shared Notion workspace (Celeste provides).
4. Google Drive access to a specific per-deal parent folder, if Mark approves — **not** the entire Drive.

What he **does not get**:

- Direct Firestore access (not even read).
- The Cloud Run console.
- GitHub repo access.
- The admin PIN.
- GCS bucket credentials.
- Any production secrets beyond his scoped API key.
- Customer PII in bulk — API responses will be redacted unless explicitly whitelisted for a given integration flow.

### Key rotation cadence

| Secret | Rotation | Trigger |
|-----|-----|-----|
| `ADMIN_PIN_HASH` | Every 90 days or on partner change | Scheduled + reactive |
| `THO_API_KEY` (Etai) | End of Etai's engagement (within 7 days of final payment) | Reactive |
| `THO_API_KEY` (general) | 180 days | Scheduled |
| `RESEND_API_KEY` | On suspected compromise | Reactive |
| `PII_ENCRYPTION_KEY` | Never rotate without migration plan (re-encrypts stored ciphertext) | With migration |

## 7. Delete-protection & blast-radius

### Immediate safety gaps to close

1. **Firestore `(default)` in `tho-ai-agent` has `DELETE_PROTECTION_DISABLED`.** Enable:

    ```bash
    gcloud firestore databases update --database="(default)" \
      --delete-protection --project=tho-ai-agent
    ```

2. **GCS bucket `tho-secure-documents` should have object versioning + lifecycle retention.** Audit and enable:

    ```bash
    gcloud storage buckets update gs://tho-secure-documents \
      --versioning --project=tho-ai-agent
    ```

3. **`sapphire-479610` is load-bearing for DNS.** Add a note in its description so nobody deletes it:

    ```bash
    gcloud projects update sapphire-479610 \
      --update-labels=do-not-delete=true,role=dns-host \
      --account=aristotlespec@gmail.com
    ```

4. **Cloud Run revision traffic**: keep at least the last 3 revisions for fast rollback. Use `gcloud run services describe` to confirm.

### Backup posture

- **Firestore**: no scheduled export currently. Add a Cloud Scheduler job that runs `gcloud firestore export gs://<backup-bucket>/<ts>/` weekly.
- **GCS generated PDFs**: retention via versioning (recommended above).
- **Code**: GitHub remote (`arigatoexpress/Project-Go-Forward`) is the source of truth.

## 8. Audit

### Structured audit trail (`audit_log.py`)

Sensitive admin and partner actions write a structured record to the Firestore
`audit_log` collection via `log_admin_action(...)` (mutations only — reads are
not logged so the signal isn't drowned out). Each entry carries:

| Field | Source | Notes |
|-----|-----|-----|
| `timestamp` | server UTC ISO8601 | — |
| `actor` | `_audit_actor(request)` | SHA256-prefixed admin-token id (`admin:<12hex>`) or `partner:<8hex>` key fingerprint — never the raw token/key |
| `action` | call site | from `ALLOWED_ACTIONS`; unknown values warn (drift detector) |
| `target_type` / `target_id` | call site | entity kind + id (deal/customer/inventory/lead/crm_task/document/email/session) |
| `ip` | Configured `X-Forwarded-For` hop from the right | `TRUSTED_PROXY_HOPS` (compatibility default 1); validate ingress topology before promotion |
| `user_agent` | request header | capped to 300 chars |
| `details` | call site | IDs / field-name deltas / counts only — `_sanitize_details` strips any PII-shaped key |

Read the trail at `GET /api/admin/audit-log` (admin-gated, filterable by
actor/action/target/since).

### Instrumented actions

- **Auth**: admin PIN verify (`admin.login`).
- **Deals**: create / update / status transition (`status_from`→`status_to`) / generate-document / generate-packet.
- **Customers**: create / update (admin) and create via partner API (`partner:<fp>` actor).
- **Inventory**: create / update / delete-or-retire / bulk-import / photo upload / reorder / delete.
- **Documents**: generate / generate-batch / sales-contract (legacy) / e-sign send (`document.esign_send`) / e-sign complete / share.
- **Leads & CRM**: lead update (field names only) / CRM task create + update.
- **Email**: custom send — recipient is recorded as a non-reversible SHA256 fingerprint, never the address; subject/body recorded only as lengths.
- **Integration-key usage**: every `/api/v1/*` request is logged (`_log_partner_api_request`) with the key fingerprint (not the key), endpoint, method, caller IP, and auth result.

### What we don't log

- Any PII field value (see §3) — `details` carries field *names*, IDs, counts, and fingerprints only.
- Full request/response bodies.
- Secrets, raw tokens, raw API keys, raw PINs, raw SSNs, or email/phone addresses.

### Future enhancements

- Per-key partner dashboards over the `/api/v1/*` request logs to drive rotation decisions.
- Mirror state-change audit entries into the `activities/` Firestore collection used by PM entities for a unified activity feed.


### PR #383 proxy topology release gate

The default of one hop is **not evidence of the production topology**. Do not
promote this change until a zero-traffic candidate has been checked through each
supported ingress path. A chain ending in the connecting client needs one hop;
a chain ending in `client, load-balancer` needs two. Record the revision, ingress
path, observed chain shape (redact addresses), and expected selected client.
Verify two independent clients get separate limiter buckets, and that changing
an untrusted supplied prefix does not change either client's bucket. Validate
that direct-service access cannot bypass the trusted ingress assumptions. If
paths have different suffix shapes, one global hop count is insufficient;
resolve ingress trust before promotion. Do not infer topology from header length.
Malformed selected hops and chains shorter than the configured count fall back
to the socket peer without selecting an earlier untrusted token.

Distributed failed logins emit `admin_pin_global_failures` for operator alerting.
They do not globally deny authentication. Per-IP lockout, SlowAPI limits, and
email-code expiry, attempt limits, and single-use checks remain enforced.

## 9. Data retention purge (R13)

Chat sessions, lead and contact submissions, auth leftovers, and similar
personal or transient Firestore data have a manual purge. It ships disabled.
Periods in `config.yaml` are proposed until the owner confirms them. Business
records, registered passkeys, and the audit trail are not in this purge.
See [DATA_RETENTION_PURGE.md](DATA_RETENTION_PURGE.md).
