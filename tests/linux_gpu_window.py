"""Check the optional native window under a real X11 window manager (no audio)."""
from contextlib import closing
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

from Xlib import display, error

from ace_acceptance import REPO_ROOT, make_rgb24_avi, states_map
from sync_probe import child, WindowProbe


class GpuWindow(unittest.TestCase):
    def test_idle_clock_wakes_before_end_and_advances(self):
        """Use the production timer, without an ACE script or fixed test cadence."""
        with tempfile.TemporaryDirectory(prefix="auto-video-clock-") as tmp:
            root = Path(tmp)
            make_rgb24_avi(root / "a.avi", nframes=60)
            make_rgb24_avi(root / "b.avi", nframes=120)
            env = dict(os.environ, AUTO_VM_WINDOW="1601x882", WINIT_X11_SCALE_FACTOR="1")
            for key in ("AUTO_UI_SCRIPT", "AUTO_UI_HOLD_MS", "AUTO_UI_TICK_INTERVAL_MS", "AUTO_UI_EVIDENCE_PATH"):
                env.pop(key, None)
            cmd = [sys.executable, REPO_ROOT / "play.py", "--renderer", "gpu-next", "--metrics", root]
            log = root / "metrics.log"
            samples = []
            deadline = time.monotonic() + 45
            with log.open("w") as writer, child(cmd, env=env, stdout=writer, stderr=writer) as proc:
                with log.open() as reader:
                    while proc.poll() is None and time.monotonic() < deadline:
                        for line in reader:
                            if line.startswith("[auto-video] {"):
                                data = json.loads(line.split(" ", 1)[1])
                                if data.get("time") is not None:
                                    samples.append((data["time"], data.get("controls_idle")))
                        # The first clip lasts 6 seconds. A longer time proves
                        # automatic selection of the second file.
                        if samples and samples[-1][0] > 6.2:
                            break
                        time.sleep(0.2)
                self.assertIsNone(proc.poll(), log.read_text()[-1300:])
            self.assertTrue(any(0.5 < pos < 4 and idle for pos, idle in samples), samples)
            self.assertTrue(any(4.5 < pos < 6 and idle is False for pos, idle in samples), samples)
            self.assertTrue(any(pos > 6.2 and idle for pos, idle in samples), samples)

    def test_file_dialog_hides_native_child_and_cancel_restores_it(self):
        with tempfile.TemporaryDirectory(prefix="auto-video-gpu-") as tmp, closing(display.Display()) as conn:
            root = Path(tmp)
            source, evidence = root / "color.avi", root / "ev.json"
            make_rgb24_avi(source, nframes=600)
            # Allow a cold GPU context to initialize before opening the modal.
            env = dict(os.environ, HOME=tmp, XDG_CACHE_HOME=tmp, XDG_CONFIG_HOME=tmp,
                       AUTO_VM_WINDOW="1601x882", WINIT_X11_SCALE_FACTOR="1",
                       AUTO_UI_HOLD_MS="45000", AUTO_UI_TICK_INTERVAL_MS="40",
                       AUTO_UI_EVIDENCE_PATH=str(evidence),
                       AUTO_UI_SCRIPT="300:clickmsg:0:LocalPick,400:clickmsg:0:Cancel,550:clickmsg:0:VolUp")
            cmd = [sys.executable, REPO_ROOT / "play.py", "--renderer", "gpu-next", "--metrics", source]
            mapped = []
            deadline = time.monotonic() + 60
            with (root / "log").open("w+") as log, child(cmd, env=env, stdout=log, stderr=log) as proc:
                probe = WindowProbe(conn, proc.pid, True)
                while proc.poll() is None and time.monotonic() < deadline:
                    try:
                        if probe.select():
                            visible = "child" in probe.last
                            if not mapped or mapped[-1] != visible:
                                mapped.append(visible)
                    except error.XError:
                        pass
                    time.sleep(0.08)
                log.seek(0)
                data = log.read()
                self.assertEqual(proc.poll(), 0, data[-1200:])
            ev = json.loads(evidence.read_text())
            events = [entry["msg"] for entry in ev["dispatch_log"] if entry["msg"] != "OnTime"]
            self.assertIn('"renderer":"gpu', data, (events[-15:], data[-900:]))
            self.assertIn("PickCancelled", events)
            self.assertFalse(states_map(ev)["st_picker_open"])
            self.assertFalse(states_map(ev)["st_media_error"])
            self.assertIn("101", "".join(str(int(v)) for v in mapped),
                          (mapped, events[-15:], data[-1100:]))


if __name__ == "__main__":
    unittest.main()
