"""Document Center synthetic: fake Full New Home packet, no sends, no prod writes."""

import json
import os
from pathlib import Path

import pytest

from scripts import doccenter_synthetic
from tools.document_quality import validate_document_quality
from tools.pii_guard import validate_no_pii_in_text

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "doccenter-synthetic.yml"


@pytest.fixture
def clean_home(monkeypatch, tmp_path):
    """Point Path.home() at an empty directory so a developer gcloud login is not consulted."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    return home


def test_refuses_production_project(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "tho-ai-agent")

    with pytest.raises(doccenter_synthetic.SyntheticRefused) as caught:
        doccenter_synthetic.assert_safe_to_run()

    assert caught.value.code == "prod_environment"
    assert "tho-ai-agent" not in str(caught.value)


def test_refuses_explicit_credential_without_echoing_file_body(monkeypatch, tmp_path):
    marker = "credential-file-body-marker"
    credential = tmp_path / "adc.json"
    credential.write_text(
        json.dumps(
            {"type": "service_account", "project_id": "tho-ai-agent", "private_key": marker}
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(credential))

    with pytest.raises(doccenter_synthetic.SyntheticRefused) as caught:
        doccenter_synthetic.assert_safe_to_run()

    assert caught.value.code == "prod_environment"
    assert marker not in str(caught.value)


def test_refuses_credential_file_with_no_project(monkeypatch, tmp_path):
    credential = tmp_path / "adc.json"
    credential.write_text(json.dumps({"type": "service_account"}), encoding="utf-8")
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(credential))

    with pytest.raises(doccenter_synthetic.SyntheticRefused):
        doccenter_synthetic.assert_safe_to_run()


def test_refuses_gcloud_config_pointed_at_production(tmp_path):
    config = tmp_path / "config_default"
    config.write_text("[core]\nproject = tho-ai-agent\n", encoding="utf-8")

    with pytest.raises(doccenter_synthetic.SyntheticRefused):
        doccenter_synthetic.assert_safe_to_run(
            gcloud_config=config,
            adc_path=tmp_path / "missing-adc.json",
        )


def test_user_adc_without_project_is_not_a_prod_project(tmp_path):
    adc = tmp_path / "adc.json"
    adc.write_text(json.dumps({"type": "authorized_user", "client_id": "local"}), encoding="utf-8")
    config = tmp_path / "config_default"
    config.write_text("[core]\naccount = local\n", encoding="utf-8")

    doccenter_synthetic.assert_safe_to_run(gcloud_config=config, adc_path=adc)


def test_refuses_cloud_run_runtime(monkeypatch):
    monkeypatch.setenv("K_SERVICE", "project-go-forward")

    with pytest.raises(doccenter_synthetic.SyntheticRefused):
        doccenter_synthetic.assert_safe_to_run()


def test_refuses_non_local_firestore_host(monkeypatch):
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "firestore.googleapis.com:443")

    with pytest.raises(doccenter_synthetic.SyntheticRefused):
        doccenter_synthetic.assert_safe_to_run()


def test_isolation_reuses_test_switches_and_strips_send_credentials(monkeypatch, clean_home):
    assert clean_home.is_dir()
    monkeypatch.setenv("RESEND_API_KEY", "re_synthetic_not_a_real_key")
    monkeypatch.setenv("DOCUSEAL_API_TOKEN", "docuseal-synthetic-token")
    monkeypatch.setenv("THO_DISABLE_GCS_UPLOADS", "0")
    monkeypatch.delenv("FIRESTORE_EMULATOR_HOST", raising=False)

    doccenter_synthetic.apply_test_isolation()

    assert os.environ.get("THO_DISABLE_GCS_UPLOADS") == "1"
    assert os.environ.get("THO_DISABLE_DRIVE_MIRRORING") == "1"
    assert doccenter_synthetic._emulator_host_is_local(os.environ["FIRESTORE_EMULATOR_HOST"])
    assert "RESEND_API_KEY" not in os.environ
    assert "DOCUSEAL_API_TOKEN" not in os.environ
    assert os.environ["GOOGLE_CLOUD_PROJECT"] != "tho-ai-agent"


def test_synthetic_deal_clears_intake_and_quality_precheck(clean_home):
    assert clean_home.is_dir()
    doccenter_synthetic.apply_test_isolation()
    deal = doccenter_synthetic.build_synthetic_deal()

    assert deal.buyer_first_name == "Test"
    assert deal.buyer_last_name == "Synthetic"
    assert deal.buyer_ssn == "000-00-0000"
    assert deal.buyer_email.endswith("@example.com")
    assert deal.is_new is True
    assert doccenter_synthetic.validate_for_documents(deal) == {}

    data = doccenter_synthetic.form_fill(deal)
    assert "deal_id" not in data
    assert data["buyer_name"] == "Test Synthetic"
    assert validate_document_quality(data) == []
    expected = doccenter_synthetic.preview_packet_templates(doccenter_synthetic.PACKET_NAME, data)
    assert len(expected) >= doccenter_synthetic.MIN_FORMS
    for template in doccenter_synthetic._ANCHOR_TEMPLATES:
        assert template in expected
    for template in doccenter_synthetic._EXCLUDED_TEMPLATES:
        assert template not in expected
    assert doccenter_synthetic.document_engine_v2._engine._quality_gate(data, expected) is None


def test_placeholder_buyer_name_still_blocks_precheck():
    data = doccenter_synthetic.form_fill(doccenter_synthetic.build_synthetic_deal())
    data["buyer_name"] = "Sample Buyer"

    issues = validate_document_quality(data)

    assert any(issue.code == "placeholder_text" and issue.field == "buyer_name" for issue in issues)


def test_prod_project_does_not_generate(monkeypatch):
    monkeypatch.setenv("GCP_PROJECT_ID", "tho-ai-agent")

    summary = doccenter_synthetic.run_check()

    assert summary == {
        "check_name": "doccenter_synthetic",
        "status": "FAIL",
        "duration_seconds": summary["duration_seconds"],
        "forms_checked": 0,
        "failure_reason": "prod_environment",
    }
    assert summary["duration_seconds"] >= 0
    leftover = list(
        Path(doccenter_synthetic.document_tools.OUTPUT_DIR).glob("*Test_Synthetic*.pdf")
    )
    assert leftover == []


def test_cli_full_new_home_packet_emits_one_clean_summary(capsys, tmp_path, clean_home):
    assert clean_home.is_dir()
    summary_path = tmp_path / "summary.json"

    code = doccenter_synthetic.main(["--summary-file", str(summary_path)])

    captured = capsys.readouterr()
    lines = [line for line in captured.out.splitlines() if line.strip()]
    assert lines, captured.err
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert code == 0
    assert payload["check_name"] == "doccenter_synthetic"
    assert payload["status"] == "PASS"
    assert payload["failure_reason"] is None
    assert payload["forms_checked"] >= doccenter_synthetic.MIN_FORMS
    assert payload["duration_seconds"] >= 0
    assert set(payload) == {
        "check_name",
        "duration_seconds",
        "failure_reason",
        "forms_checked",
        "status",
    }
    assert summary_path.read_text(encoding="utf-8").strip() == lines[0]
    assert validate_no_pii_in_text(lines[0])["clean"]
    assert "000-00-0000" not in lines[0]
    assert "@" not in lines[0]
    assert "Synthetic" not in lines[0]
    leftover = list(
        Path(doccenter_synthetic.document_tools.OUTPUT_DIR).glob("*Test_Synthetic*.pdf")
    )
    assert leftover == []


def test_workflow_is_read_only_daily_schedule():
    text = WORKFLOW.read_text(encoding="utf-8")

    assert "30 13 * * *" in text
    assert "workflow_dispatch" in text
    assert "contents: read" in text
    assert "bigquery_logwatch" in text
    assert "secrets." not in text
    assert "gcloud" not in text
    assert "upload-artifact" not in text
    assert "doccenter_synthetic.py" in text
