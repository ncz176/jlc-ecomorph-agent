"""Tests for ecomorph.bridge (detector, CLI driver, and atomic TransactionGuard)."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
from unittest.mock import patch

import pytest

from ecomorph.bridge import (
    EdaInstallation,
    LcedaCliDriver,
    TransactionGuard,
    detect_eda_cli,
)


def test_detect_eda_cli_live_or_graceful() -> None:
    info = detect_eda_cli(probe_timeout=15, run_probe=True)
    assert isinstance(info, EdaInstallation)
    d = info.to_dict()
    assert "executable" in d and "warnings" in d
    if info.ok:
        assert Path(info.executable).is_file()
        assert info.edition in {"mainland", "international"}
        assert info.cli_capable is True
        assert info.version


def test_live_cli_doctor_mode_and_progressive_doc() -> None:
    info = detect_eda_cli(probe_timeout=15, run_probe=True)
    if not info.ok:
        pytest.skip("JLCEDA Pro / EasyEDA Pro desktop client not installed in this environment")

    driver = LcedaCliDriver(executable=info.executable, default_timeout=20)
    doc_res = driver.doctor()
    assert doc_res.ok is True
    assert isinstance(doc_res.value, dict)
    assert "endpoint" in doc_res.value

    mode_res = driver.mode_query()
    assert mode_res.ok is True
    assert mode_res.value.get("mode") in {"ONLINE", "HALF_OFFLINE", "OFFLINE"}

    search_res = driver.doc_query(namespace="api", search="drc")
    assert search_res.ok is True
    assert search_res.value.get("total", 0) >= 1


def test_doc_query_enforces_progressive_disclosure() -> None:
    driver = LcedaCliDriver(dry_run=True)

    bare = driver.doc_query(namespace="api")
    assert bare.ok is False
    assert bare.error is not None
    assert bare.error["code"] == "PROGRESSIVE_DOC_REQUIRED"

    mixed = driver.doc_query(namespace="format", search="wire", class_name="TWire")
    assert mixed.ok is False
    assert mixed.error is not None
    assert mixed.error["code"] == "INVALID_QUERY"

    bad_ns = driver.doc_query(namespace="unknown", search="drc")
    assert bad_ns.ok is False
    assert bad_ns.error["code"] == "INVALID_NAMESPACE"


def test_validate_format_catches_nested_failure() -> None:
    driver = LcedaCliDriver(executable="C:/fake/lceda-pro.exe", dry_run=False)
    nested_payload = json.dumps(
        {
            "ok": True,
            "value": {
                "ok": False,
                "summary": {"errors": 2, "warnings": 0},
                "problems": [{"line": 4, "field": "net", "message": "missing net"}],
            },
            "logs": [],
            "durationMs": 5,
        }
    )
    fake_proc = subprocess.CompletedProcess(
        args=["C:/fake/lceda-pro.exe"],
        returncode=0,
        stdout=nested_payload,
        stderr="",
    )
    with patch("ecomorph.bridge.cli_driver.subprocess.run", return_value=fake_proc):
        res = driver.validate_format("C:/proj/sch/Main/Sheet1.esch2")

    assert res.ok is False
    assert res.error is not None
    assert res.error["code"] == "FORMAT_VALIDATION_FAILED"
    assert res.error["summary"]["errors"] == 2


def test_invoke_js_uses_code_file_and_checks_inner_source_error() -> None:
    driver = LcedaCliDriver(executable="C:/fake/lceda-pro.exe", dry_run=False)
    captured_cmds: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        captured_cmds.append(cmd)
        idx = cmd.index("--code-file")
        code_file = Path(cmd[idx + 1])
        assert code_file.is_file()
        assert "waitForPersistReady" in code_file.read_text(encoding="utf-8")
        return subprocess.CompletedProcess(
            args=cmd,
            returncode=0,
            stdout=json.dumps(
                {
                    "ok": True,
                    "value": {"ok": False, "error": {"code": "PERSIST_TIMEOUT", "message": "timeout"}},
                    "logs": [],
                    "durationMs": 12,
                }
            ),
            stderr="",
        )

    with patch("ecomorph.bridge.cli_driver.subprocess.run", side_effect=fake_run):
        res = driver.invoke_js(
            session_id="s1",
            code="return await eda.sch_SourceDocument.waitForPersistReady({ projectId: 'p1' });",
            args={"projectId": "p1"},
        )

    assert len(captured_cmds) == 1
    assert "--code-file" in captured_cmds[0]
    assert res.ok is False
    assert res.error["code"] == "PERSIST_TIMEOUT"

    bad_args_res = driver.invoke_js(session_id="s1", code="return 1;", args=["bad"])  # type: ignore[arg-type]
    assert bad_args_res.ok is False
    assert bad_args_res.error["code"] == "INVALID_ARGS"


def test_transaction_guard_rollback_restores_exact_sha256(tmp_path: Path) -> None:
    proj = tmp_path / "demo_eprj3"
    (proj / "sch" / "Main").mkdir(parents=True)
    (proj / "pcb").mkdir(parents=True)
    eprj3_file = proj / "demo.eprj3"
    sch_file = proj / "sch" / "Main" / "Sheet1.esch2"
    pcb_file = proj / "pcb" / "Main.epcb2"

    eprj3_file.write_text('{"name":"demo"}\n', encoding="utf-8")
    sch_file.write_text('{"type":"DOCHEAD","ticket":1}||{"docType":"SCH_PAGE"}|\n', encoding="utf-8")
    pcb_file.write_text('{"type":"DOCHEAD","ticket":1}||{"docType":"PCB"}|\n', encoding="utf-8")

    guard = TransactionGuard(proj)
    manifest = guard.begin()
    assert len(manifest.file_hashes) == 3

    # Simulate failed mutation: modify existing, delete one, add rogue artifact
    sch_file.write_text("CORRUPTED", encoding="utf-8")
    pcb_file.unlink()
    rogue = proj / "sch" / "Main" / "Rogue.esch2"
    rogue.write_text("ROGUE", encoding="utf-8")

    diff = guard.diff()
    assert diff.modified == ["sch/Main/Sheet1.esch2"]
    assert diff.deleted == ["pcb/Main.epcb2"]
    assert diff.added == ["sch/Main/Rogue.esch2"]

    result = guard.rollback()
    assert result.ok is True
    assert result.rolled_back is True
    assert result.verified_restore is True
    assert result.post_hashes == result.pre_hashes
    assert not rogue.exists()
    assert pcb_file.is_file()
    assert "SCH_PAGE" in sch_file.read_text(encoding="utf-8")


def test_transaction_guard_context_manager_auto_rollback_on_exception(tmp_path: Path) -> None:
    proj = tmp_path / "ctx_eprj3"
    proj.mkdir()
    target = proj / "board.eprj3"
    target.write_text("ORIGINAL", encoding="utf-8")

    with pytest.raises(RuntimeError, match="DRC_REGRESSION"):
        with TransactionGuard(proj):
            target.write_text("BROKEN", encoding="utf-8")
            (proj / "extra.tmp").write_text("123", encoding="utf-8")
            raise RuntimeError("DRC_REGRESSION")

    assert target.read_text(encoding="utf-8") == "ORIGINAL"
    assert not (proj / "extra.tmp").exists()


def test_transaction_guard_commit_persists_changes(tmp_path: Path) -> None:
    proj = tmp_path / "commit_eprj3"
    proj.mkdir()
    target = proj / "board.eprj3"
    target.write_text("V1", encoding="utf-8")

    with TransactionGuard(proj) as tx:
        target.write_text("V2", encoding="utf-8")
        diff = tx.diff()
        assert diff.modified == ["board.eprj3"]

    assert target.read_text(encoding="utf-8") == "V2"


def test_transaction_guard_preserves_snapshot_on_hash_mismatch(tmp_path: Path) -> None:
    """回归验证：当回滚后 SHA-256 校验失败时，严禁销毁快照目录，保留最后一份正确拷贝。"""
    proj = tmp_path / "mismatch_eprj3"
    proj.mkdir()
    target = proj / "board.eprj3"
    target.write_text("ORIG", encoding="utf-8")

    guard = TransactionGuard(proj, backup_root=tmp_path / "backups")
    manifest = guard.begin()
    snap_dir = Path(manifest.snapshot_dir)
    assert snap_dir.is_dir()

    # 篡改快照文件导致回滚后 SHA-256 与清单不一致
    (snap_dir / "board.eprj3").write_text("CORRUPTED_SNAP", encoding="utf-8")
    res = guard.rollback(cleanup_backup=True)
    assert res.ok is False
    assert res.verified_restore is False
    assert snap_dir.is_dir(), "校验失败时不得删除备份快照目录"
