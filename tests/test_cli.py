"""End-to-end tests for ecomorph.cli subcommands and fixtures."""

from __future__ import annotations

import json
from pathlib import Path
import shutil

from ecomorph.cli import main


FIXTURES = Path(__file__).resolve().parent / "fixtures"


def test_cli_audit_and_heal(tmp_path: Path, capsys) -> None:
    healed_out = tmp_path / "healed.json"
    rc = main(["audit", "--input", str(FIXTURES / "case02_unsafe_usbc_555.json"), "--heal-output", str(healed_out), "--json"])
    assert rc == 0
    captured = json.loads(capsys.readouterr().out)
    assert captured["audit"]["total_findings"] >= 5
    assert len(captured["applied_patches"]) >= 5
    assert captured["post_audit"]["total_findings"] == 0
    assert healed_out.is_file()


def test_cli_eco_plan_generates_markdown(tmp_path: Path, capsys) -> None:
    eco_md = tmp_path / "ECO.md"
    rc = main(["eco-plan", "--input", str(FIXTURES / "case03_ldo_swap.json"), "--output", str(eco_md), "--json"])
    assert rc == 0
    captured = json.loads(capsys.readouterr().out)
    assert captured["ok"] is True
    assert captured["locked_verification"]["locked_components_untouched"] is True
    assert eco_md.is_file()
    text = eco_md.read_text(encoding="utf-8")
    assert "SGM2036-ADJYN5G/TR" in text


def test_cli_tx_demo_rollback(tmp_path: Path, capsys) -> None:
    proj_copy = tmp_path / "sample_eprj3"
    shutil.copytree(FIXTURES / "sample_eprj3", proj_copy)
    rc = main(["tx-demo", "--project-dir", str(proj_copy), "--simulate-failure", "--json"])
    assert rc == 0
    captured = json.loads(capsys.readouterr().out)
    assert captured["transaction"]["rolled_back"] is True
    assert captured["transaction"]["verified_restore"] is True
    assert not (proj_copy / "_ecomorph_injected_fault.tmp").exists()


def test_cli_vendors_export(tmp_path: Path, capsys) -> None:
    rc = main(["vendors", "--export-dir", str(tmp_path), "--json"])
    assert rc == 0
    captured = json.loads(capsys.readouterr().out)
    assert len(captured["vendors"]) == 10
    assert Path(captured["exported"]["json"]).is_file()
    assert Path(captured["exported"]["markdown"]).is_file()


def test_cli_extract_and_audit_project_dir(tmp_path: Path, capsys) -> None:
    case01_v2 = Path(__file__).resolve().parents[1] / "cases" / "case01_usbc_555_breather" / "v2_healed_eprj3"
    out_json = tmp_path / "extracted.json"
    rc = main(["extract", "--project-dir", str(case01_v2), "--output", str(out_json), "--json"])
    assert rc == 0
    extracted = json.loads(capsys.readouterr().out)
    assert out_json.is_file()
    assert extracted["components"]["C1"]["rated_voltage"] == 16.0
    assert "R_CC1" in extracted["components"]

    rc2 = main(["audit", "--project-dir", str(case01_v2), "--strict", "--json"])
    assert rc2 == 0
    audited = json.loads(capsys.readouterr().out)
    assert audited["audit"]["passed"] is True
    assert audited["audit"]["total_findings"] == 0


def test_cli_typo_field_returns_exit_2_json_error(tmp_path: Path, capsys) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"components": {"C1": {"category": "capacitor", "rated_volatge": 6.3}}}), encoding="utf-8")
    rc = main(["audit", "--input", str(bad), "--json"])
    assert rc == 2
    err_obj = json.loads(capsys.readouterr().out)
    assert err_obj["ok"] is False
    assert err_obj["error"]["code"] == "SEMANTIC_GRAPH_VALIDATION_ERROR"
