"""Tests for custom_components/roger_bconnect/api.py (no Home Assistant needed).

Run: python3 -m unittest discover -s tests -v
"""

import asyncio
import importlib.util
import json
import pathlib
import sys
import unittest
from urllib.parse import parse_qs

API_PATH = pathlib.Path(__file__).parents[1] / "custom_components" / "roger_bconnect" / "api.py"
_spec = importlib.util.spec_from_file_location("roger_api", API_PATH)
api = importlib.util.module_from_spec(_spec)
sys.modules["roger_api"] = api
_spec.loader.exec_module(api)


def http_json(obj, status="200 OK"):
    body = json.dumps(obj).encode()
    return (
        f"HTTP/1.1 {status}\r\nServer: NetSoftware-httpd/0.3\r\n"
        f"Content-Type: application/json\r\n\r\n"
    ).encode() + body


class FakeDevice:
    """Fake BConnect: handler(path, form) -> raw bytes response."""

    def __init__(self, handler):
        self.handler = handler
        self.requests = []
        self.server = None
        self.port = None

    async def __aenter__(self):
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *exc):
        self.server.close()
        await self.server.wait_closed()

    async def _handle(self, reader, writer):
        head = await reader.readuntil(b"\r\n\r\n")
        lines = head.decode().split("\r\n")
        path = lines[0].split()[1]
        length = 0
        for line in lines[1:]:
            if line.lower().startswith("content-length:"):
                length = int(line.split(":", 1)[1])
        body = (await reader.readexactly(length)).decode() if length else ""
        form = {k: v[0] for k, v in parse_qs(body).items()}
        self.requests.append((path, form))
        writer.write(self.handler(path, form))
        await writer.drain()
        writer.close()

    def client(self, **kw):
        return api.RogerBConnectClient("127.0.0.1", port=self.port, **kw)


FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def capture(name):
    return json.loads((FIXTURES / name).read_text())


STATUS_OPEN = {"result": True, "actionMot1": 5, "unknownPosMot1": False, "actionMot2": 0,
               "unknownPosMot2": False, "posMot1": 0, "posMot2": 0, "powerStatus": 0}


class GateStatusTests(unittest.TestCase):
    def st(self, **over):
        return api.GateStatus.from_payload({**STATUS_OPEN, **over})

    def test_open(self):
        s = self.st()
        self.assertEqual(s.action, api.GateAction.OPEN)
        self.assertIs(s.is_closed, False)
        self.assertEqual(s.position, 100)
        self.assertEqual(s.power, api.PowerStatus.MAINS)

    def test_closed_position_inverted(self):
        s = self.st(actionMot1=6, posMot1=15)
        self.assertIs(s.is_closed, True)
        self.assertEqual(s.position, 0)

    def test_closing_midway(self):
        s = self.st(actionMot1=3, posMot1=9)
        self.assertTrue(s.is_closing)
        self.assertTrue(s.is_moving)
        self.assertEqual(s.position, 40)

    def test_stopped_states_are_not_closed(self):
        for a in (2, 4):
            self.assertIs(self.st(actionMot1=a, posMot1=1).is_closed, False)

    def test_unknown_position_idle_maps_to_unknown(self):
        s = self.st(actionMot1=5, unknownPosMot1=True)
        self.assertEqual(s.action, api.GateAction.UNKNOWN)
        self.assertIsNone(s.is_closed)
        self.assertIsNone(s.position)

    def test_unknown_position_while_moving_keeps_action(self):
        s = self.st(actionMot1=1, unknownPosMot1=True)
        self.assertTrue(s.is_opening)
        self.assertIsNone(s.position)

    def test_unblocked_and_garbage(self):
        self.assertIsNone(self.st(actionMot1=7).is_closed)
        self.assertEqual(self.st(actionMot1=99).action, api.GateAction.UNKNOWN)
        self.assertIsNone(self.st(powerStatus=9).power)


class ClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_get_gate_status(self):
        async with FakeDevice(lambda p, f: http_json(STATUS_OPEN)) as dev:
            s = await dev.client().get_gate_status()
        self.assertEqual(s.action, api.GateAction.OPEN)
        self.assertEqual(dev.requests, [("/ajax/get-registers", {"key": "034"})])

    async def test_status_result_false_raises(self):
        async with FakeDevice(lambda p, f: http_json({"result": False})) as dev:
            with self.assertRaises(api.RogerCommandError):
                await dev.client().get_gate_status()

    async def test_send_command_ok(self):
        async with FakeDevice(lambda p, f: http_json({"key": 10, "result": True})) as dev:
            await dev.client().send_command(api.GateCommand.CLOSE)
        self.assertEqual(dev.requests, [("/ajax/set-register",
                                         {"key": "201", "index": "65535", "value": "2"})])

    async def test_send_command_refused_without_pin(self):
        async with FakeDevice(lambda p, f: http_json({"key": 10, "result": False})) as dev:
            with self.assertRaises(api.RogerCommandError):
                await dev.client().send_command(api.GateCommand.OPEN)
        self.assertEqual(len(dev.requests), 1)

    async def test_send_command_retries_after_login(self):
        state = {"logged": False}

        def handler(path, form):
            if path == "/ajax/login":
                state["logged"] = form.get("pin") == "1234"
                return http_json({"logged": state["logged"], "error": 0 if state["logged"] else 4})
            return http_json({"key": 10, "result": state["logged"]})

        async with FakeDevice(handler) as dev:
            await dev.client(pin="1234").send_command(api.GateCommand.STOP)
        self.assertEqual([p for p, _ in dev.requests],
                         ["/ajax/set-register", "/ajax/login", "/ajax/set-register"])

    async def test_bad_pin_raises_auth_error(self):
        def handler(path, form):
            if path == "/ajax/login":
                return http_json({"logged": False, "error": 4})
            return http_json({"key": 10, "result": False})

        async with FakeDevice(handler) as dev:
            with self.assertRaises(api.RogerAuthError):
                await dev.client(pin="0000").send_command(api.GateCommand.STOP)

    async def test_http09_not_found_raises_connection_error(self):
        async with FakeDevice(lambda p, f: b"File: '/expeth/info' Not Found!") as dev:
            with self.assertRaises(api.RogerConnectionError):
                await dev.client().get_status()

    async def test_http09_json_body_is_accepted(self):
        async with FakeDevice(lambda p, f: json.dumps(STATUS_OPEN).encode()) as dev:
            data = await dev.client().get_status()
        self.assertEqual(data["actionMot1"], 5)

    async def test_device_info(self):
        payload = capture("get-registers_001.json")
        async with FakeDevice(lambda p, f: http_json(payload)) as dev:
            info = await dev.client().get_device_info()
        self.assertEqual(info.model, "B70/1DCHP")
        self.assertEqual(info.serial, "0000000000000000")
        self.assertEqual(info.module_fw, "0.72.033")
        self.assertEqual(info.control_unit_fw, "P3.00")
        self.assertEqual(dev.requests[0][1]["key"], "001")

    async def test_unreachable(self):
        client = api.RogerBConnectClient("127.0.0.1", port=1, timeout=1)
        with self.assertRaises(api.RogerConnectionError):
            await client.get_status()


class AdminParsingTests(unittest.TestCase):
    def test_device_info_maneuvers(self):
        info = api.DeviceInfo.from_payload(capture("get-registers_001.json"))
        self.assertEqual(info.maneuvers, 1300)

    def test_io_state(self):
        io = api.IOState.from_payload(capture("get-registers_009.json"))
        self.assertEqual(set(io.commands), {"AP", "CH", "PP", "PED", "ORO", "RX1", "RX2"})
        enabled = {n for n, i in io.safety.items() if i.enabled}
        self.assertEqual(enabled, {"ST", "FT1", "FA", "FC", "SB"})
        self.assertFalse(io.safety["FT1"].active)
        self.assertEqual(io.safety["FT1"].terminal, 13)
        self.assertEqual(io.alarms, [])

    def test_io_alarm_listed(self):
        io = api.IOState.from_payload({"count": 1, "alarms": [[2, 2, 0, "PROT"]],
                                       "cmdIO": [], "securityIO": []})
        self.assertEqual(io.alarms, ["PROT"])

    def test_events(self):
        ev = api.parse_events(capture("get-registers_040.json"))
        self.assertEqual(ev[0].seq, 61)
        self.assertEqual(ev[0].text, "Safety activation: FCA1")
        self.assertEqual(ev[0].status_text, "Completely open")
        self.assertEqual(ev[0].safety_inputs, ["FCA1"])
        cmd = next(e for e in ev if e.seq == 56)
        self.assertEqual(cmd.text, "BConnect local command: AP")
        self.assertEqual(cmd.command_inputs, ["AP"])
        self.assertEqual(cmd.status_text, "Completely closed")

    def test_runtime_scaling(self):
        rt = api.parse_runtime({"parameters": [["AMP", 25, 0, 0, 2, 1, 3, 6, 1, 1, 0],
                                               ["RPM", 1200, 0, 0, 3, 0, 4, 4, 0, 1, 0],
                                               ["LUN", 32767, 0, 0, 9, 0, 4, 2, 0, 1, 0]]})
        self.assertEqual(rt, {"AMP": 2.5, "RPM": 1200, "LUN": None})


class AdminClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_admin_without_pin_raises(self):
        async with FakeDevice(lambda p, f: http_json({"result": False})) as dev:
            with self.assertRaises(api.RogerAuthError):
                await dev.client().get_io()
        self.assertEqual(dev.requests, [])

    async def test_admin_relogin_on_expired_session(self):
        state = {"logged": False}
        payload = capture("get-registers_009.json")

        def handler(path, form):
            if path == "/ajax/login":
                state["logged"] = form.get("pin") == "4321"
                return http_json({"logged": state["logged"], "error": 0})
            return http_json(payload if state["logged"] else {"result": False})

        async with FakeDevice(handler) as dev:
            io = await dev.client(pin="4321").get_io()
        self.assertIn("FT1", io.safety)
        self.assertEqual([p for p, _ in dev.requests],
                         ["/ajax/get-registers", "/ajax/login", "/ajax/get-registers"])


if __name__ == "__main__":
    unittest.main()
