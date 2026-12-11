"""Smoke test: the BCR Weather window opens; every preset in weather.yaml builds, emits particles and cleans up."""

from pathlib import Path

import omni.kit.app
import omni.kit.test
import omni.ui as ui
import omni.usd
import yaml

from ..emitter import Emitter
from ..extension import TITLE

PRESETS = Path(__file__).resolve().parent.parent / "weather.yaml"
FRAMES = 60
DT = 1.0 / 60.0


class TestWeather(omni.kit.test.AsyncTestCase):
    async def setUp(self):
        await omni.usd.get_context().new_stage_async()
        self.stage = omni.usd.get_context().get_stage()
        self.cfg = yaml.safe_load(PRESETS.read_text())

    async def test_window(self):
        self.assertIsNotNone(ui.Workspace.get_window(TITLE))

    async def test_presets(self):
        sc = self.cfg["scene"]
        app = omni.kit.app.get_app()
        for name in (k for k in self.cfg if k != "scene"):
            with self.subTest(preset=name):
                em = Emitter(self.stage, name, self.cfg[name], sc["gravity"], sc["ground_z"])
                for _ in range(FRAMES):
                    em.step(DT)
                    await app.next_update_async()
                self.assertGreater(em.live, 0)
                self.assertLessEqual(em.live, self.cfg[name]["max_particles"])

                root = f"/World/Weather/{name}"
                self.assertTrue(self.stage.GetPrimAtPath(f"{root}/particles").IsValid())
                self.stage.RemovePrim(root)
                self.assertFalse(self.stage.GetPrimAtPath(root).IsValid())
        self.stage.RemovePrim("/World/Weather")
