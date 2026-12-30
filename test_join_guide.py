"""Local-only checks. No USB, disk image downloads, invitations or remote sessions."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import join_usb as join


class GuideTests(unittest.IsolatedAsyncioTestCase):
    async def test_local_checks(self):
        d = SimpleNamespace(serial="test")
        ld = AsyncMock(paired=True, udid=d.serial, product_version="16.7.1", all_values={"ProductType":"iPhone1,1"})
        ld.__aenter__.return_value = ld
        status = {"app":{"package":join.usb.APP}, "automation":{"ready":True},
                  "run_mode":{"code":"agent"}, "runtime":{"is_script_running":False}}
        with patch.object(join.usb, "connect", return_value=ld), \
                patch.object(join, "prerequisites") as prerequisites, \
                patch.object(join.usb, "probe") as probe, patch.object(join, "https") as request, \
                patch.object(join.usb, "foreground") as launch:
            async def read():
                return await join.inspect_phone("a"*64, d, None)

            ld.paired = False
            self.assertEqual((await read())["checks"], ["usb"])
            ld.paired = True
            for checks, step in [((True,False,False),0), ((False,True,False),2), ((True,True,False),3)]:
                prerequisites.return_value = checks
                probe.return_value = None
                self.assertEqual((await read())["guide"], step)
            prerequisites.return_value = (True,True,True)
            probe.return_value = status
            result = await read()
            self.assertEqual(result["guide"], 4)
            self.assertEqual(len(result["checks"]), 8)
            status["runtime"]["is_script_running"] = True
            self.assertTrue((await read())["blocked"])
            request.assert_not_called()
            launch.assert_not_called()

    async def test_prepare_and_auto(self):
        key = "a"*64
        with tempfile.TemporaryDirectory() as tmp, patch.object(join,"ROOT",Path(tmp)), \
                patch.object(join,"https") as request, patch.object(join,"emit"), \
                patch.object(join, "selected_connection", AsyncMock(return_value=AsyncMock())) as conn, \
                patch.object(join.usb, "identify", return_value=("iPhone1,1","16.7")), \
                patch.object(join, "activate") as activate, patch.object(join, "upload") as upload:
            with self.assertRaises(join.Stop):
                await join.process(key,None,None,dict(op="resume"))
            conn.assert_not_called()
            await join.process(key,None,None,dict(op="prepare"))
            activate.assert_awaited_once()
            self.assertEqual(list(Path(tmp).iterdir()), [])
            upload.assert_not_called()
            request.assert_not_called()

    async def test_activation(self):
        state = dict(app=dict(package=join.usb.APP),run_mode=dict(code="agent"),automation=dict(ready=True))
        with patch.object(join,"prerequisites",return_value=(True,True,False)), \
                patch.object(join,"image_dir", return_value="fixture"), patch.object(join.usb,"mount") as mount, \
                patch.object(join.usb,"foreground") as launch, patch.object(join.asyncio,"sleep"), \
                patch.object(join.usb,"probe",side_effect=[None,state]):
            self.assertEqual(await join.activate(None,None,False,lambda _:None),state)
            mount.assert_awaited_once()
            launch.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
