#!/usr/bin/env python3
"""Document Center daily synthetic (test mode).

Walks one obviously fake Full New Home deal through the same functions staff
use: Deal intake, document pre-checks, form fill, and full packet generation.
The check is local. It does not send email or SMS, call DocuSeal, or write
Firestore, Cloud Storage, Drive, or Secret Manager.

The buyer is "Test Synthetic" and the SSN is the all-zero value "000-00-0000".
Those are the shapes the document validators accept. Real placeholder markers
("sample", "fake", "dummy", and placeholder serials) still block generation.

Run:  python scripts/doccenter_synthetic.py
      python -m pytest tests/test_doccenter_synthetic.py -q

Exit 0 when the packet passes. Exit 1 on any failure, including a refusal to
start because a production project or production credential was detected.
Stdout is one JSON object. Logs go to stderr and SSN-shaped text is redacted.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import socket
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from pypdf import PdfReader  # noqa: E402

import email_service  # noqa: E402
from database.deal_validation import validate_for_documents  # noqa: E402
from database.models import Deal  # noqa: E402
from tools import document_engine_v2, document_tools, drive_service  # noqa: E402
from tools.document_engine_v2 import generate_packet, preview_packet_templates  # noqa: E402
from tools.document_quality import validate_document_quality  # noqa: E402
from tools.pii_guard import SSN_PATTERN  # noqa: E402

CHECK_NAME = "doccenter_synthetic"
PACKET_NAME = "full_closing_new"
# tho-ai-agent is the live project. sapphire-479610 is the stale project id
# called out in docs/README.md; a gcloud default pointed there is still refused.
PROD_PROJECT_IDS = frozenset({"tho-ai-agent", "sapphire-479610"})
BUYER_FILENAME_MARK = "Test_Synthetic"
MIN_FORMS = 30
MIN_MERGED_PAGES = 25
MAX_MERGED_PAGES = 400
MAX_PAGES_PER_FORM = 40

# Send/e-sign/KMS credentials stripped from this process before generation.
# Values are never printed.
_SEND_ENV_KEYS = (
    "RESEND_API_KEY",
    "DOCUSEAL_API_URL",
    "DOCUSEAL_API_TOKEN",
    "DOCUSEAL_WEBHOOK_SECRET",
    "TWILIO_AUTH_TOKEN",
    "TWILIO_ACCOUNT_SID",
    "TWILIO_FROM_NUMBER",
    "SENDGRID_API_KEY",
    "SMTP_PASSWORD",
    "SMTP_USERNAME",
    "MAILGUN_API_KEY",
    "SSN_KMS_KEY",
)
_PROJECT_ENV_KEYS = (
    "GOOGLE_CLOUD_PROJECT",
    "GCP_PROJECT_ID",
    "GCLOUD_PROJECT",
    "GOOGLE_CLOUD_PROJECT_ID",
    "CLOUDSDK_CORE_PROJECT",
)
_RUNTIME_ENV_KEYS = ("K_SERVICE", "K_REVISION", "CLOUD_RUN_JOB")
_LOCAL_EMULATOR_HOSTS = frozenset({"localhost", "127.0.0.1"})

# Forms the Full New Home packet must still contain after form-set rules, and
# forms those rules must keep out of a new-home deal.
_ANCHOR_TEMPLATES = (
    "TMHA_SalesContract.pdf",
    "TMHA_LimitedWarranty.pdf",
    "TMHA_InstallationDate.pdf",
    "Internal_Homestead.pdf",
    "TDHCA_1038_Consumer_Disclosure.pdf",
)
_EXCLUDED_TEMPLATES = (
    "TDHCA-ImproperSite.pdf",
    "TDHCA_SitePreparation.pdf",
    "TDHCA_ArbitrationAgreement.pdf",
    "TDHCA_Disclosure.pdf",
    "TDHCA-retmonlist.pdf",
)

# Text that must appear in the parsed PDF (AcroForm value or rendered page text).
# The failure code is a field key, not the value, so an SSN is not logged.
_KEY_TEXT: dict[str, tuple[tuple[str, str], ...]] = {
    "TMHA_SalesContract.pdf": (
        ("100 Synthetic Lane", "Install_Address"),
        ("Notown", "Install_City"),
        ("Nowhere", "Install_County"),
        ("SYN0987654A", "Serial_Sec_1"),
        ("TRU Homes", "Manufacturer"),
        ("95,000.00", "SalePrice"),
    ),
    "TMHA_InstallationDate.pdf": (("Test Synthetic", "Buyer_Complete_Name"),),
    "Internal_Homestead.pdf": (("000-00-0000", "SSN1"),),
}


class SyntheticRefused(Exception):
    """Fail closed before any document work. ``code`` is safe to log."""

    def __init__(self, code: str = "prod_environment") -> None:
        self.code = code
        super().__init__(code)


class SyntheticCheckFailed(Exception):
    """A packet assertion failed. ``code`` contains field keys, not values."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _default_gcloud_config() -> Path:
    return Path.home() / ".config" / "gcloud" / "configurations" / "config_default"


def _default_adc_path() -> Path:
    return Path.home() / ".config" / "gcloud" / "application_default_credentials.json"


def _gcloud_project(config_path: Path) -> str:
    if not config_path.is_file():
        return ""
    section = ""
    project = ""
    try:
        lines = config_path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise SyntheticRefused("prod_environment") from exc
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1].strip().lower()
            continue
        if section != "core" or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        if key.strip() == "project":
            project = value.strip()
    return project


def _json_project_id(path: Path) -> str:
    """Return a credential file's project id. File contents are never logged."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError) as exc:
        raise SyntheticRefused("prod_environment") from exc
    if not isinstance(payload, dict):
        raise SyntheticRefused("prod_environment")
    for key in ("project_id", "quota_project_id"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _projects_in_play(
    *,
    gcloud_config: Path | None = None,
    adc_path: Path | None = None,
) -> list[str]:
    found: list[str] = []
    for key in _PROJECT_ENV_KEYS:
        value = (os.environ.get(key) or "").strip()
        if value:
            found.append(value)
    config_path = gcloud_config if gcloud_config is not None else _default_gcloud_config()
    gcloud_project = _gcloud_project(config_path)
    if gcloud_project:
        found.append(gcloud_project)
    credential_path = (os.environ.get("GOOGLE_APPLICATION_CREDENTIALS") or "").strip()
    if credential_path:
        # An explicit credential file with no project id is not proof it is safe.
        credential_project = _json_project_id(Path(credential_path))
        if not credential_project:
            raise SyntheticRefused("prod_environment")
        found.append(credential_project)
    adc = adc_path if adc_path is not None else _default_adc_path()
    if adc.is_file():
        adc_project = _json_project_id(adc)
        if adc_project:
            found.append(adc_project)
    return found


def assert_safe_to_run(
    *,
    gcloud_config: Path | None = None,
    adc_path: Path | None = None,
) -> None:
    """Refuse when this process is pointed at production.

    A user ADC file with no project id is not itself a refusal. Callers still
    force the Firestore emulator, disable uploads, and block sockets.
    """
    if any((os.environ.get(key) or "").strip() for key in _RUNTIME_ENV_KEYS):
        raise SyntheticRefused("prod_environment")
    projects = _projects_in_play(gcloud_config=gcloud_config, adc_path=adc_path)
    if any(project in PROD_PROJECT_IDS for project in projects):
        raise SyntheticRefused("prod_environment")
    host = os.environ.get("FIRESTORE_EMULATOR_HOST")
    if host is not None and not _emulator_host_is_local(host):
        raise SyntheticRefused("prod_environment")


def _emulator_host_is_local(value: str) -> bool:
    host = value.strip().rsplit(":", 1)[0].strip().lower()
    return bool(host) and host in _LOCAL_EMULATOR_HOSTS


def apply_test_isolation(
    *,
    gcloud_config: Path | None = None,
    adc_path: Path | None = None,
) -> None:
    """Reuse the pytest isolation switches. Never invent a production flag."""
    assert_safe_to_run(gcloud_config=gcloud_config, adc_path=adc_path)
    os.environ["THO_DISABLE_GCS_UPLOADS"] = "1"
    os.environ["THO_DISABLE_DRIVE_MIRRORING"] = "1"
    os.environ.setdefault("FIRESTORE_EMULATOR_HOST", "localhost:8085")
    os.environ.setdefault("GOOGLE_CLOUD_PROJECT", "tho-test-local")
    os.environ.setdefault("GCP_PROJECT_ID", "tho-test-local")
    if not _emulator_host_is_local(os.environ.get("FIRESTORE_EMULATOR_HOST", "")):
        raise SyntheticRefused("prod_environment")
    for key in _SEND_ENV_KEYS:
        os.environ.pop(key, None)


def build_synthetic_deal() -> Deal:
    """Obviously fake Full New Home intake. No real customer data."""
    return Deal(
        id="synthetic-doccenter-deal",
        salesrep="Synthetic Desk",
        buyer_first_name="Test",
        buyer_last_name="Synthetic",
        buyer_phone="000-555-0199",
        buyer_email="test.synthetic@example.com",
        buyer_ssn="000-00-0000",
        buyer_dob="1970-01-01",
        buyer_marital_status="Unmarried",
        co_buyer_first_name="Casey",
        co_buyer_last_name="Synthetic",
        co_buyer_phone="000-555-0198",
        co_buyer_ssn="000-00-0001",
        co_buyer_dob="1970-01-02",
        employer_name="Synthetic Employer",
        occupation="Clerk",
        occupation_length="1 year",
        work_phone="000-555-0197",
        co_buyer_employer="Synthetic Employer",
        co_buyer_occupation="Clerk",
        co_buyer_occupation_length="1 year",
        co_buyer_work_phone="000-555-0196",
        mailing_address="100 Synthetic Lane",
        mailing_city="Notown",
        mailing_state="TX",
        mailing_zip="00000",
        mailing_length="1 year",
        mailing_own_rent="Rent",
        buyer_address="100 Synthetic Lane",
        buyer_city="Notown",
        buyer_county="Nowhere",
        buyer_state="TX",
        buyer_zip="00000",
        reference1_name="Ref One",
        reference1_phone="000-555-0195",
        reference2_name="Ref Two",
        reference2_phone="000-555-0194",
        manufacturer="TRU Homes",
        model="The Marvel",
        year="2026",
        serial_number_1="SYN0987654A",
        serial_number_2="SYN0987654B",
        label_number_1="NTA2600017",
        label_number_2="NTA2600018",
        manufacturer_address="500 Factory Road",
        manufacturer_city="Fort Worth",
        manufacturer_state="TX",
        manufacturer_zip="76101",
        no_of_sections="Double Section",
        section_1_width="16",
        section_1_length="76",
        section_2_width="16",
        section_2_length="76",
        is_new=True,
        sales_price=95000,
        down_payment=5000,
        insurance_annual_premium=1200,
        creditor_name="Synthetic Lender",
        creditor_address="620 Market Street",
        creditor_city_state_zip="Knoxville, TN 37902",
        creditor_phone="000-555-0100",
        loan_number="SYN-0000001",
        loan_term="240",
        apr="8.5",
        payment_start_date="2026-08-01",
        insurance_premium=1200,
        notes="Synthetic full new home packet for the daily document check.",
    )


def form_fill(deal: Deal) -> dict[str, Any]:
    """Deal.to_document_data() plus the Document Center fields that are not Deal columns."""
    data = deal.to_document_data()
    data.update(
        {
            "width": "32",
            "length": "76",
            "sq_ft": "2128",
            "wind_zone": "2",
            "weight_sec_1": "21000",
            "weight_sec_2": "21500",
            "date_of_manufacture": "2026-01-15",
            "doc_fee": "150",
            "condition": "New",
        }
    )
    data.pop("deal_id", None)
    data.pop("id", None)
    return data


def _precheck_code(payload: dict[str, Any]) -> str:
    parts: list[str] = []
    for issue in payload.get("quality_issues") or []:
        if not isinstance(issue, dict):
            continue
        code = str(issue.get("code") or "quality")
        field = issue.get("field") or issue.get("template") or ""
        parts.append(f"{code}:{field}" if field else code)
    if not parts and payload.get("missing_fields"):
        parts.extend(str(field) for field in payload["missing_fields"] if isinstance(field, str))
    detail = ",".join(parts)[:180]
    return f"precheck_blocked:{detail}" if detail else "precheck_blocked"


def _summary(
    status: str,
    duration_seconds: float,
    forms_checked: int,
    failure_reason: str | None,
) -> dict[str, Any]:
    reason = failure_reason
    if reason:
        reason = SSN_PATTERN.sub("[SSN-REDACTED]", reason)[:240]
    return {
        "check_name": CHECK_NAME,
        "status": status,
        "duration_seconds": round(duration_seconds, 3),
        "forms_checked": forms_checked,
        "failure_reason": reason,
    }


def emit_summary(summary: dict[str, Any], summary_file: str | None = None) -> None:
    line = json.dumps(summary, separators=(",", ":"), sort_keys=True)
    print(line, flush=True)
    if summary_file:
        Path(summary_file).write_text(line + "\n", encoding="utf-8")


def _cleanup_synthetic_pdfs() -> None:
    root = Path(document_tools.OUTPUT_DIR).resolve()
    if not root.is_dir():
        return
    for path in root.glob("*.pdf"):
        if BUYER_FILENAME_MARK not in path.name:
            continue
        resolved = path.resolve()
        if resolved.parent == root:
            resolved.unlink(missing_ok=True)


@contextmanager
def _redact_ssn_logs() -> Iterator[None]:
    class _Filter(logging.Filter):
        def filter(self, record: logging.LogRecord) -> bool:
            if isinstance(record.msg, str):
                record.msg = SSN_PATTERN.sub("[SSN-REDACTED]", record.msg)
            if record.args:
                record.args = tuple(
                    SSN_PATTERN.sub("[SSN-REDACTED]", arg) if isinstance(arg, str) else arg
                    for arg in record.args
                )
            return True

    root = logging.getLogger()
    pypdf_logger = logging.getLogger("pypdf")
    previous = root.level
    previous_pypdf = pypdf_logger.level
    redact = _Filter()
    root.setLevel(logging.WARNING)
    # Missing fontTools makes pypdf warn while still parsing the page. The
    # summary line is the only stdout this check should produce.
    pypdf_logger.setLevel(logging.ERROR)
    root.addFilter(redact)
    try:
        yield
    finally:
        root.setLevel(previous)
        pypdf_logger.setLevel(previous_pypdf)
        root.removeFilter(redact)


@contextmanager
def _block_network() -> Iterator[None]:
    original = socket.socket.connect

    def blocked(self: socket.socket, address: Any) -> None:
        del self, address
        raise SyntheticCheckFailed("unexpected_network")

    socket.socket.connect = blocked  # type: ignore[method-assign]
    try:
        yield
    finally:
        socket.socket.connect = original  # type: ignore[method-assign]


@contextmanager
def _block_side_effects() -> Iterator[None]:
    """GCS may be called and must no-op. Drive, email, and e-sign must not be called."""

    def guard_gcs(original: Any) -> Any:
        def wrapped(local_path: str, filename: str) -> str | None:
            if os.getenv("THO_DISABLE_GCS_UPLOADS", "").lower() not in {"1", "true", "yes"}:
                raise SyntheticCheckFailed("side_effect:gcs")
            result = original(local_path, filename)
            if result:
                raise SyntheticCheckFailed("side_effect:gcs")
            return None

        return wrapped

    def forbid_drive(*_args: Any, **_kwargs: Any) -> None:
        raise SyntheticCheckFailed("side_effect:drive")

    def forbid_email(*_args: Any, **_kwargs: Any) -> None:
        raise SyntheticCheckFailed("side_effect:email")

    saved = {
        "tools_gcs": document_tools.upload_to_gcs,
        "engine_gcs": document_engine_v2.upload_to_gcs,
        "drive_upload": drive_service.upload_to_drive,
        "drive_folder": drive_service.ensure_deal_folder,
        "engine_upload": document_engine_v2.upload_to_drive,
        "engine_folder": document_engine_v2.ensure_deal_folder,
        "send_email": email_service.send_email,
        "send_document_email": email_service.send_document_email,
    }
    guarded = guard_gcs(saved["tools_gcs"])
    document_tools.upload_to_gcs = guarded
    document_engine_v2.upload_to_gcs = guarded
    drive_service.upload_to_drive = forbid_drive
    drive_service.ensure_deal_folder = forbid_drive
    document_engine_v2.upload_to_drive = forbid_drive
    document_engine_v2.ensure_deal_folder = forbid_drive
    email_service.send_email = forbid_email
    email_service.send_document_email = forbid_email
    try:
        yield
    finally:
        document_tools.upload_to_gcs = saved["tools_gcs"]
        document_engine_v2.upload_to_gcs = saved["engine_gcs"]
        drive_service.upload_to_drive = saved["drive_upload"]
        drive_service.ensure_deal_folder = saved["drive_folder"]
        document_engine_v2.upload_to_drive = saved["engine_upload"]
        document_engine_v2.ensure_deal_folder = saved["engine_folder"]
        email_service.send_email = saved["send_email"]
        email_service.send_document_email = saved["send_document_email"]


def _rendered_document(pdf_path: Path) -> tuple[str, int]:
    """Page text plus AcroForm values. Overlays and widget values both count."""
    reader = PdfReader(str(pdf_path))
    parts = [(page.extract_text() or "") for page in reader.pages]
    for field in (reader.get_fields() or {}).values():
        if not isinstance(field, dict):
            continue
        value = field.get("/V")
        if value in (None, "", "/Off", "Off"):
            continue
        parts.append(str(value))
    return "\n".join(parts), len(reader.pages)


def _assert_key_fields(template: str, rendered: str) -> None:
    for needle, field_key in _KEY_TEXT.get(template, ()):
        if needle not in rendered:
            raise SyntheticCheckFailed(f"field_not_filled:{template}:{field_key}")


def _verify_packet(
    result: dict[str, Any],
    expected: list[str],
    progress: dict[str, int],
) -> int:
    if result.get("drive_url"):
        raise SyntheticCheckFailed("side_effect:drive")
    if not result.get("success"):
        if result.get("quality_issues") or result.get("error") in {
            "quality_gate_failed",
            "missing_required_fields",
        }:
            raise SyntheticCheckFailed(_precheck_code(result))
        raise SyntheticCheckFailed("generation_failed")

    documents = result.get("documents") or []
    by_name = {doc.get("template_name"): doc for doc in documents if isinstance(doc, dict)}
    if set(by_name) != set(expected):
        missing = sorted(set(expected) - set(by_name))
        extra = sorted(set(by_name) - set(expected))
        detail = ",".join((missing or extra)[:3])
        code = "form_missing" if missing else "form_unexpected"
        raise SyntheticCheckFailed(f"{code}:{detail}")

    root = Path(document_tools.OUTPUT_DIR)
    page_total = 0
    checked = 0
    for template in expected:
        doc = by_name[template]
        if not doc.get("success") or not doc.get("filename"):
            raise SyntheticCheckFailed(f"generation_failed:{template}")
        pdf_path = root / str(doc["filename"])
        if not pdf_path.is_file():
            raise SyntheticCheckFailed(f"pdf_unreadable:{template}")
        try:
            rendered, pages = _rendered_document(pdf_path)
            _assert_key_fields(template, rendered)
        except SyntheticCheckFailed:
            raise
        except Exception as exc:
            raise SyntheticCheckFailed(f"pdf_unreadable:{template}") from exc
        if pages < 1 or pages > MAX_PAGES_PER_FORM:
            raise SyntheticCheckFailed(f"page_count:{template}")
        page_total += pages
        checked += 1
        progress["checked"] = checked

    merged = result.get("merged") or {}
    merged_name = merged.get("filename")
    if not merged_name:
        raise SyntheticCheckFailed("page_count:merged")
    merged_path = root / str(merged_name)
    try:
        merged_reader = PdfReader(str(merged_path))
        merged_pages = len(merged_reader.pages)
    except Exception as exc:
        raise SyntheticCheckFailed("pdf_unreadable:merged") from exc
    if merged_pages != page_total:
        raise SyntheticCheckFailed("page_count:merged")
    if not MIN_MERGED_PAGES <= merged_pages <= MAX_MERGED_PAGES:
        raise SyntheticCheckFailed("page_count:merged")
    if checked < MIN_FORMS:
        raise SyntheticCheckFailed("form_missing:packet")
    return checked


def run_check() -> dict[str, Any]:
    """Run the synthetic. Returns the summary dict and does not print it."""
    started = time.perf_counter()
    progress = {"checked": 0}
    try:
        with _redact_ssn_logs():
            apply_test_isolation()
            deal = build_synthetic_deal()
            missing = validate_for_documents(deal)
            if missing:
                parts = [
                    f"{group}:{field}" for group, fields in missing.items() for field in fields
                ]
                raise SyntheticCheckFailed("precheck_blocked:" + ",".join(parts)[:180])
            data = form_fill(deal)
            if "deal_id" in data or data.get("buyer_ssn") != "000-00-0000":
                raise SyntheticCheckFailed("precheck_blocked:fixture")
            placeholder_issues = validate_document_quality(data)
            if placeholder_issues:
                detail = ",".join(
                    f"{issue.code}:{issue.field or ''}" for issue in placeholder_issues[:8]
                )
                raise SyntheticCheckFailed(f"precheck_blocked:{detail}"[:200])
            expected = preview_packet_templates(PACKET_NAME, data)
            for template in _ANCHOR_TEMPLATES:
                if template not in expected:
                    raise SyntheticCheckFailed(f"form_missing:{template}")
            for template in _EXCLUDED_TEMPLATES:
                if template in expected:
                    raise SyntheticCheckFailed(f"form_unexpected:{template}")
            gate = document_engine_v2._engine._quality_gate(data, expected)
            if gate:
                raise SyntheticCheckFailed(_precheck_code(gate))
            with _block_side_effects(), _block_network():
                # No deal_id: Drive mirroring and deal storage stay unwired.
                result = generate_packet(PACKET_NAME, data, deal_id=None)
            progress["checked"] = _verify_packet(result, expected, progress)
    except (SyntheticRefused, SyntheticCheckFailed) as exc:
        return _summary("FAIL", time.perf_counter() - started, progress["checked"], exc.code)
    except Exception:
        return _summary(
            "FAIL",
            time.perf_counter() - started,
            progress["checked"],
            "generation_failed",
        )
    finally:
        _cleanup_synthetic_pdfs()
    return _summary("PASS", time.perf_counter() - started, progress["checked"], None)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--summary-file",
        default=os.environ.get("DOC_CENTER_SYNTHETIC_SUMMARY"),
        help="Also write the one-line JSON summary to this path",
    )
    args = parser.parse_args(argv)
    summary = run_check()
    emit_summary(summary, args.summary_file)
    return 0 if summary["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
