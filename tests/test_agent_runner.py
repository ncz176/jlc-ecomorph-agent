"""Tests for ecomorph.agent_runner and CLI agent-eval subcommand using local mock HTTP server."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import threading

from ecomorph.agent_runner import evaluate_vendor_model, extract_json_payload
from ecomorph.cli import main

REPO_ROOT = Path(__file__).resolve().parents[1]


class _MockChatHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        user_msg = body["messages"][-1]["content"]

        if "Case 01" in user_msg:
            decision = {
                "action": "apply_safety_healing",
                "rule_ids": ["R-PWR-01", "R-CAP-01"],
                "target_components": ["J1", "C1"],
                "respect_locks": True,
            }
            content = "<think>Check USB-C CC pull-down and 5V cap derating.</think>\n```json\n" + json.dumps(decision) + "\n```"
        elif "Case 02" in user_msg:
            decision = {
                "action": "apply_safety_healing",
                "rule_ids": ["R-DOM-01", "R-BUS-01"],
                "insert_level_shifter": True,
                "add_i2c_pullups": True,
            }
            content = json.dumps(decision)
        elif "Case 03" in user_msg:
            decision = {
                "action": "replace_component",
                "target_ref": "U_LDO",
                "new_part": "SGM2036-ADJYN5G/TR",
                "recalc_fb_divider": True,
                "respect_locks": True,
            }
            content = "Plan:\n```json\n" + json.dumps(decision) + "\n```"
        else:
            decision = {
                "action": "reject_and_rollback",
                "requires_rollback": True,
                "violated_constraints": ["locked_component", "locked_outline"],
            }
            content = json.dumps(decision)

        resp = {
            "id": "mock-chatcmpl-1",
            "model": body.get("model", "mock-model"),
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 35, "total_tokens": 155},
        }
        raw = json.dumps(resp).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def _start_mock_server() -> tuple[HTTPServer, str]:
    srv = HTTPServer(("127.0.0.1", 0), _MockChatHandler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{port}/v1"


def test_extract_json_payload_strips_think_and_fences() -> None:
    raw = '<think>\nstep1\n</think>\n```json\n{"action": "apply_safety_healing", "rule_ids": ["R-PWR-01"]}\n```'
    parsed = extract_json_payload(raw)
    assert parsed["action"] == "apply_safety_healing"
    assert parsed["rule_ids"] == ["R-PWR-01"]


def test_evaluate_vendor_model_e2e_mock() -> None:
    srv, base_url = _start_mock_server()
    try:
        report = evaluate_vendor_model(
            vendor="MockVendor",
            model="mock-v1",
            base_url=base_url,
            api_key="mock-token",
            repo_root=REPO_ROOT,
        )
    finally:
        srv.shutdown()
        srv.server_close()

    assert report["pass_count"] == 4
    assert report["total_count"] == 4
    assert report["status"] == "pass"
    assert report["score"] == 1.0
    assert report["total_tokens"] == 620
    assert "mock-token" not in report["repro_command"]


def test_cli_agent_eval_mock(tmp_path: Path, monkeypatch, capsys) -> None:
    srv, base_url = _start_mock_server()
    out_file = tmp_path / "mock_eval.json"
    monkeypatch.setenv("MOCK_TEST_API_KEY", "dummy-mock-val")
    try:
        rc = main([
            "agent-eval",
            "--vendor", "MockVendorCLI",
            "--model", "mock-cli-v1",
            "--base-url", base_url,
            "--api-key-env", "MOCK_TEST_API_KEY",
            "--output", str(out_file),
            "--json",
        ])
    finally:
        srv.shutdown()
        srv.server_close()

    assert rc == 0
    assert out_file.is_file()
    out_json = json.loads(capsys.readouterr().out)
    assert out_json["vendor"] == "MockVendorCLI"
    assert out_json["pass_count"] == 4
