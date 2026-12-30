"""Offline enrollment and recovery checks with USB and HTTPS doubles."""
import ast
import asyncio
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import join_usb as join


class AddressTests(unittest.TestCase):
    def test_address(self):
        a = join.parse_site({"address": " 192.0.2.1:18868 "})
        self.assertEqual(a, dict(ip="192.0.2.1", port=18868))
        self.assertEqual(join.site_key(a, "abc"), hashlib.sha256(b"192.0.2.1abc").hexdigest())
        for bad in (None, 1, "", "00.0.1.1:443", "0.0.0.0:80", "224.0.0.1:80", "256.0.0.1:443",
                    "::1", "https://192.0.2.1:443", "192.0.2.1", "192.0.2.1:443/foo",
                    "192.0.2.1:0", "192.0.2.1:65536", "192.0.2.1:0443", "192.0.2.1:80:80"):
            with self.assertRaises(join.Stop):
                join.parse_site(dict(address=bad))
        for bad in (None, "", 1, "a", "a..b", "*.example.org", "evil.org/", "a:443", "192.0.2.2"):
            with self.assertRaises(join.Stop):
                join.certificate_name(a, dict(cert_host=bad))

    def test_phone_port(self):
        tree = ast.parse(Path(__file__).with_name("phone.py").read_text())
        tree.body = [n for n in tree.body if getattr(n, "name", "") == "fleet_socket"]
        ns = {}
        exec(compile(tree, "phone.py", "exec"), ns)
        for route in ("feed", "device-ws"):
            self.assertEqual(ns["fleet_socket"]({"ip": "192.0.2.1", "port": 9443}, route),
                             "wss://192.0.2.1:9443/fleet/" + route)

    def test_switch_and_restore(self):
        first, second = "192.0.2.1:18868", "192.0.2.1:9443"
        calls = []
        device = dict(id="usb-" + "0"*16, project="CodexCloud_1234abcd", key="fake", token="fake")

        def reply(host, port, path, limit, obj, proof):
            self.assertEqual(path, "/fleet/join")
            address = f"{host}:{port}"
            if obj["op"] == "info":
                self.assertEqual(obj, {"op": "info"})
                return json.dumps({"protocol":"fleet-join/1.2"})
            calls.append((address, obj["op"], proof))
            state = "online" if obj["op"] == "verify" else "approved"
            grant = dict(device, cert_host="Relay.example.org" if address == first else host)
            return json.dumps(dict(id=device["id"], state=state, device=grant))

        def run(address, op="scan", **extra):
            args = dict(address=address, op=op, consent=True)
            with patch("sys.stdin", io.StringIO(json.dumps(dict(args, **extra)))), patch.object(join, "emit") as emit:
                asyncio.run(join.run())
                return emit.call_args_list[0].kwargs

        with tempfile.TemporaryDirectory() as folder, patch.object(join, "ROOT", Path(folder)), \
                patch.object(join, "BASE", Path(folder)), patch.object(join, "https", reply), \
                patch.object(join.usb, "devices", return_value={"fake": AsyncMock()}), \
                patch.object(join, "selected_connection", AsyncMock(return_value=AsyncMock())), \
                patch.object(join.usb, "identify", return_value=("iPhone", "16.7")), \
                patch.object(join.usb, "start", AsyncMock()), patch.object(join, "activate", return_value={"runtime":{"is_script_running":False}}), \
                patch.object(join.usb, "running", return_value=False), patch.object(join, "upload") as upload:
            (Path(folder) / "template.txt").write_text("# DEVICE_CONFIG")
            a, b = run(first)["handle"], run(second)["handle"]
            self.assertNotEqual(a, b)
            with self.assertRaises(join.Stop):
                run(second, "join", selected=[a])
            with patch.object(join, "https", return_value=b"{}") as incompatible:
                with self.assertRaises(join.Stop):
                    run(first, "join", selected=[a], code="A" * 24)
                self.assertEqual(incompatible.call_count, 1)
                self.assertEqual(incompatible.call_args.args[4], {"op":"info"})
            with patch.object(join, "activate", return_value={"runtime":{"is_script_running":True}}):
                run(first, "join", selected=[a], code="A"*24)
            run(first, "resume", selected=[a])
            run(first, "prepare", selected=[a])
            self.assertEqual(calls, [])
            for ip, handle, cert in [(first, a, "relay.example.org"), (second, b, "192.0.2.1")]:
                run(ip, "join", selected=[handle], code="A" * 24)
                script = upload.call_args.args[-1]
                self.assertIn(repr(ip.split(":")[0]), script)
                self.assertIn("'port': " + ip.split(":")[1], script)
                self.assertIn("'cert_host': " + repr(cert), script)
                self.assertEqual([(h, op) for h, op, _ in calls[-4:]],
                                 [(ip, op) for op in ("apply", "poll", "ack", "verify")])
            self.assertNotEqual(calls[0][2], calls[4][2])
            run(first, "join", selected=[a])
            self.assertEqual(calls[8:], [(first, op, calls[0][2]) for op in ("poll", "ack", "verify")])
            self.assertEqual(upload.call_count, 2)
            # No new application or upload during an automatic recovery.
            def active_reply(*args):
                data = json.loads(reply(*args))
                if data.get("state") == "approved":
                    return json.dumps(dict(id=device["id"], state="active"))
                return json.dumps(data)
            with patch.object(join, "https", active_reply):
                run(first, "resume", selected=[a])
            self.assertEqual(calls[-2:], [(first, op, calls[0][2]) for op in ("poll","verify")])
            self.assertEqual(upload.call_count, 2)


if __name__ == "__main__":
    unittest.main()
