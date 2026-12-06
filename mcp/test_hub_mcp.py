#!/usr/bin/env python3
"""Testes unitários do servidor MCP do hub (sem dependências externas)."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

MODULE_PATH = Path(__file__).with_name("hub_mcp.py")
_spec = importlib.util.spec_from_file_location("hub_mcp", MODULE_PATH)
hub_mcp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hub_mcp)


class HubMcpTest(unittest.TestCase):
    def rpc(self, method: str, params=None, msg_id=1):
        response = hub_mcp.process_message(
            {"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params or {}}
        )
        self.assertIsNotNone(response)
        return response

    def test_initialize_handshake(self):
        result = self.rpc(
            "initialize",
            {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "test"}},
        )["result"]
        self.assertEqual(result["protocolVersion"], "2025-11-25")
        self.assertEqual(result["serverInfo"]["name"], "agrisense-hub")
        self.assertIn("tools", result["capabilities"])
        self.assertIn("instructions", result)

    def test_initialize_falls_back_for_unknown_version(self):
        result = self.rpc("initialize", {"protocolVersion": "2099-01-01"})["result"]
        self.assertEqual(result["protocolVersion"], hub_mcp.PROTOCOL_VERSION)

    def test_tools_list_has_all_tool_names(self):
        names = [tool["name"] for tool in self.rpc("tools/list")["result"]["tools"]]
        self.assertEqual(names, list(hub_mcp.HANDLERS))
        for tool in self.rpc("tools/list")["result"]["tools"]:
            self.assertEqual(tool["inputSchema"]["type"], "object")
            self.assertIsInstance(tool["inputSchema"]["properties"], dict)

    def test_notification_has_no_response(self):
        self.assertIsNone(
            hub_mcp.process_message({"jsonrpc": "2.0", "method": "notifications/initialized"})
        )

    def test_unknown_method(self):
        self.assertEqual(self.rpc("foo/bar")["error"]["code"], -32601)

    def test_hub_status_uses_get(self):
        with mock.patch.object(hub_mcp, "http_request", return_value={"fw_version": "v1.2.30"}) as get:
            result = self.rpc("tools/call", {"name": "hub_status", "arguments": {}})["result"]
        get.assert_called_once_with("GET", "/api/info", host=None)
        self.assertFalse(result["isError"])
        self.assertIn("v1.2.30", result["content"][0]["text"])

    def test_hub_sensors_filters_by_name(self):
        sensors = [
            {"slot": 0, "name": "Sacada Branca"},
            {"slot": 4, "name": "Deposito"},
        ]
        with mock.patch.object(hub_mcp, "http_request", return_value=sensors):
            result = self.rpc(
                "tools/call", {"name": "hub_sensors", "arguments": {"name": "depos"}}
            )["result"]
        payload = json.loads(result["content"][0]["text"])
        self.assertEqual([s["slot"] for s in payload], [4])

    def test_hub_logs_limits_and_filters(self):
        logs = {
            "logs": [
                {"t": 1, "level": "info", "msg": "boot"},
                {"t": 2, "level": "error", "msg": "falha"},
                {"t": 3, "level": "error", "msg": "outra falha"},
            ]
        }
        with mock.patch.object(hub_mcp, "http_request", return_value=logs):
            result = self.rpc(
                "tools/call",
                {"name": "hub_logs", "arguments": {"level": "error", "limit": 1}},
            )["result"]
        self.assertEqual(json.loads(result["content"][0]["text"])["lines"], ["t=3ms [error] outra falha"])

    def test_command_by_name_resolves_slot_and_sends_bool(self):
        calls = []

        def fake(method, path, body=None, host=None, timeout=4.0):
            calls.append((method, path, body))
            if method == "GET":
                return [{"slot": 7, "name": "Deposito"}]
            return {"status": "ok"}

        with mock.patch.object(hub_mcp, "http_request", side_effect=fake):
            result = self.rpc(
                "tools/call",
                {"name": "hub_command", "arguments": {"name": "deposito", "state": False}},
            )["result"]
        self.assertFalse(result["isError"])
        self.assertEqual(calls[-1], ("POST", "/api/sensor/7/command", {"state": False}))

    def test_restart_requires_confirm(self):
        with mock.patch.object(hub_mcp, "http_request") as request:
            result = self.rpc("tools/call", {"name": "hub_restart", "arguments": {}})["result"]
        self.assertTrue(result["isError"])
        request.assert_not_called()

    def test_console_rejects_unknown_and_destructive_without_confirm(self):
        bad = self.rpc("tools/call", {"name": "hub_console", "arguments": {"command": "rm"}})["result"]
        self.assertTrue(bad["isError"])
        with mock.patch.object(hub_mcp, "telnet_command") as telnet:
            blocked = self.rpc("tools/call", {"name": "hub_console", "arguments": {"command": "r"}})["result"]
            self.assertTrue(blocked["isError"])
            telnet.assert_not_called()
            self.rpc("tools/call", {"name": "hub_console", "arguments": {"command": "s"}})
            telnet.assert_called_once_with("s", None)

    def test_api_blocks_ota_and_unconfirmed_post(self):
        blocked = self.rpc(
            "tools/call", {"name": "hub_api", "arguments": {"method": "POST", "path": "/api/ota"}}
        )["result"]
        self.assertTrue(blocked["isError"])
        with mock.patch.object(hub_mcp, "http_request") as request:
            result = self.rpc(
                "tools/call",
                {"name": "hub_api", "arguments": {"method": "GET", "path": "/api/config/mqtt"}},
            )["result"]
            self.assertFalse(result["isError"])
            request.assert_called_once_with("GET", "/api/config/mqtt", None, host=None)

    def test_strip_iac(self):
        self.assertEqual(hub_mcp.strip_iac(b"a\xff\xfd\x18b"), b"ab")

    def test_stdio_handshake(self):
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        ]
        proc = subprocess.run(
            [sys.executable, str(MODULE_PATH)],
            input="\n".join(json.dumps(m) for m in messages) + "\n",
            capture_output=True,
            text=True,
            timeout=10,
        )
        responses = [json.loads(line) for line in proc.stdout.splitlines()]
        self.assertEqual([r["id"] for r in responses], [1, 2])
        self.assertEqual(len(responses[1]["result"]["tools"]), len(hub_mcp.TOOLS))
        self.assertEqual(proc.returncode, 0)


if __name__ == "__main__":
    unittest.main()
