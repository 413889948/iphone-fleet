"""No hardware, credentials or live relay needed."""
import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

import fleet_usb as usb


def status(name=None, ready=True):
    return dict(app=dict(package=usb.APP), run_mode=dict(code="agent"),
                automation=dict(ready=ready), runtime=dict(is_script_running=name is not None,
                                                          current_script=dict(name=name)))


class RecoveryTests(IsolatedAsyncioTestCase):
    async def test_concurrent_attach_skip_and_reconnect(self):
        a, b = SimpleNamespace(devid=1), SimpleNamespace(devid=2)
        monitor = usb.Monitor({"a": {"id": "one"}, "b": {"id": "two"}}, lambda rows: None)
        phones = dict(a=a, b=b, unknown=SimpleNamespace(devid=3))
        started, both = [], asyncio.Event()

        async def work(d, item, report):
            started.append((d.devid, item["id"]))
            if len(started) == 2:
                both.set()
            await asyncio.wait_for(both.wait(), 1)
            report("ok", "done")

        with patch.object(usb, "attempt", work):
            await monitor.scan(phones)
            await monitor.scan(phones, retry=True)
            await asyncio.gather(*monitor.tasks.values())
            await monitor.scan(phones)
            self.assertCountEqual(started, [(1, "one"), (2, "two")])
            self.assertEqual(monitor.rows["unknown"]["state"], "skip")
            phones["a"] = SimpleNamespace(devid=4)
            await monitor.scan(phones)
            await asyncio.gather(*monitor.tasks.values())
            self.assertEqual(started[-1], (4, "one"))
            self.assertEqual(len(started), 3)
            await monitor.scan({})
            self.assertFalse(monitor.rows)

    async def test_disconnect_cancels_only_target(self):
        monitor = usb.Monitor({"a": {"id": "one"}}, lambda rows: None)
        with patch.object(usb, "attempt", AsyncMock()):
            await monitor.scan({"a": SimpleNamespace(devid=1)})
            task = monitor.tasks["a"]
            await monitor.scan({})
            self.assertTrue(task.cancelled())

    async def test_running_never_restarted(self):
        with patch.object(usb, "probe", return_value=status("same")), patch.object(usb, "request") as call:
            await usb.start(None, None, "same", print)
            with self.assertRaises(usb.Stop):
                await usb.start(None, None, "another", print)
            call.assert_not_awaited()

    async def test_agent_cold_and_unknown_run_reply(self):
        states = [None, status(ready=False), status()]
        with patch.object(usb, "probe", side_effect=states), patch.object(usb, "foreground") as launch, \
                patch.object(usb, "request", side_effect=TimeoutError) as call, patch("asyncio.sleep"):
            await usb.start("usb", "ld", "project", print)
            call.assert_awaited_once_with("usb", "module/run?name=project")
            launch.assert_awaited_once_with("ld")

    async def test_fail_closed_on_mode_or_missing_runtime(self):
        for state in (dict(status(), run_mode=dict(code="hid")),
                      dict(status(), runtime=dict(is_script_running=None))):
            with patch.object(usb, "probe", return_value=state), patch.object(usb, "request") as call:
                with self.assertRaises(usb.Stop):
                    await usb.start(None, None, "project", print)
                call.assert_not_awaited()

    async def test_image_only_if_missing_and_hash_matches(self):
        for mounted, match in ((True, False), (False, True), (False, False)):
            provider = MagicMock()
            m = provider.return_value.__aenter__.return_value
            m.is_image_mounted = AsyncMock(side_effect=[mounted, True])
            m.mount = AsyncMock()
            with patch("pymobiledevice3.services.mobile_image_mounter.DeveloperDiskImageMounter", provider), \
                    patch.object(usb, "hashes", return_value=([Path("a"), Path("b")], ["expected"])):
                item = dict(folder="example", hashes=["expected" if match else "bad"])
                if not mounted and not match:
                    with self.assertRaises(usb.Stop):
                        await usb.mount(None, item, print)
                else:
                    await usb.mount(None, item, print)
                self.assertEqual(m.mount.await_count, int(not mounted and match))

    async def test_status_required(self):
        live = dict(one=dict(online=True, waiting=True, transport="wss"))
        reply = dict(version="16.7", width=100, height=200, locked=False)
        for good in (True, False):
            with patch("client.command", side_effect=[live, dict(reply, locked=not good)]) as command:
                if good:
                    self.assertIn("WSS", await usb.verify(dict(id="one", version="16.7"), print))
                else:
                    with self.assertRaises(usb.Stop):
                        await usb.verify(dict(id="one", version="16.7"), print)
                command.assert_called_with("status", "one")

    def test_pairing_and_version_gate(self):
        d = SimpleNamespace(serial="mock")
        ld = SimpleNamespace(paired=True, udid="mock", all_values={"ProductType": "iPhone1,1"},
                             product_version="16.7.1")
        self.assertEqual(usb.identify(ld, d), ("iPhone1,1", "16.7.1"))
        ld.product_version = "17.1"
        with self.assertRaises(usb.Stop):
            usb.identify(ld, d)
        ld.product_version, ld.paired = "16.7.1", False
        with self.assertRaises(usb.Stop):
            usb.identify(ld, d)
