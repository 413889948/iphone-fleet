"""Offline enrollment and recovery checks with USB and HTTPS doubles."""
import asyncio
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import join_usb as join


class AddressTests(unittest.TestCase):
    def test_address(self):
        a = join.parse_site({"ip": " 192.0.2.1 "})
        self.assertEqual(a, dict(ip="192.0.2.1", cert_host="192.0.2.1"))
        for bad in (None, 1, "", "00.0.1.1", "0.0.0.0", "224.0.0.1", "256.0.0.1",
                    "::1", "https://192.0.2.1", "192.0.2.1:443", "192.0.2.1/foo"):
            with self.assertRaises(join.Stop):
                join.parse_site(dict(ip=bad))
        for bad in (1, "a", "a..b", "*.example.org", "evil.org/", "a:443", "192.0.2.2"):
            with self.assertRaises(join.Stop):
                join.parse_site(dict(ip=a["ip"], cert_host=bad))

    def test_switch_and_restore(self):
        first, second = "192.0.2.1", "192.0.2.2"
        calls = []
        device = dict(id="usb-" + "0"*16, project="CodexCloud_1234abcd", key="fake", token="fake")

        def reply(host, port, path, limit, obj, proof):
            self.assertEqual((port, path), (18868, "/fleet/join"))
            calls.append((host, obj["op"], proof))
            state = "online" if obj["op"] == "verify" else "approved"
            return json.dumps(dict(id=device["id"], state=state, device=device))

        def run(ip, op="scan", **extra):
            args = dict(ip=ip, op=op, consent=True, cert_host="Relay.example.org" if ip == first else "")
            with patch("sys.stdin", io.StringIO(json.dumps(dict(args, **extra)))), patch.object(join, "emit") as emit:
                asyncio.run(join.run())
                return emit.call_args_list[0].kwargs

        with tempfile.TemporaryDirectory() as folder, patch.object(join, "ROOT", Path(folder)), \
                patch.object(join, "BASE", Path(folder)), patch.object(join, "https", reply), \
                patch.object(join.usb, "devices", return_value={"fake": AsyncMock()}), \
                patch.object(join.usb, "wait_for_unlock", return_value=AsyncMock()), \
                patch.object(join.usb, "identify", return_value=("iPhone", "16.7")), \
                patch.object(join.usb, "start", AsyncMock()), patch.object(join, "activate", return_value={}), \
                patch.object(join.usb, "running", return_value=False), patch.object(join, "upload") as upload:
            (Path(folder) / "template.txt").write_text("# DEVICE_CONFIG")
            a, b = run(first)["handle"], run(second)["handle"]
            self.assertNotEqual(a, b)
            with self.assertRaises(join.Stop):
                run(second, "join", selected=[a])
            self.assertEqual(calls, [])
            for ip, handle, cert in [(first, a, "relay.example.org"), (second, b, second)]:
                run(ip, "join", selected=[handle], code="A" * 24)
                script = upload.call_args.args[-1]
                self.assertIn(repr(ip), script)
                self.assertIn("'cert_host': " + repr(cert), script)
                self.assertEqual([(h, op) for h, op, _ in calls[-4:]],
                                 [(ip, op) for op in ("apply", "poll", "ack", "verify")])
            self.assertNotEqual(calls[0][2], calls[4][2])
            run(first, "join", selected=[a])
            self.assertEqual(calls[8:], [(first, op, calls[0][2]) for op in ("poll", "ack", "verify")])
            self.assertEqual(upload.call_count, 2)


if __name__ == "__main__":
    unittest.main()
