"""Exercise the desktop launcher, native file picker and rendered Auto theme."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from PIL import ImageGrab

from linux_display import use_test_display
from ace_acceptance import REPO_ROOT, make_rgb24_avi, run_ace_window, states_map


class LinuxDesktop(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="auto-video-desktop-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.library = self.root / "empty"
        self.library.mkdir()
        self.home = self.root / "home"
        self.home.mkdir()
        self.movie = self.home / "山谷, 第 2 集.avi"
        make_rgb24_avi(self.movie, nframes=150)

    def test_pick_and_cancel(self):
        # The only item in the private HOME is a real video. Reopen the
        # chooser and cancel, verifying the first selection stays loaded.
        proc, ev = run_ace_window(
            media_root=self.library, hold_ms=20000,
            extra_env={"HOME": str(self.home), "XDG_CACHE_HOME": str(self.root / "cache"),
                       "XDG_CONFIG_HOME": str(self.root / "config")},
            script=("12:clickmsg:0:LocalPick,93:clickmsg:0:Choose,135:clickmsg:0:Confirm,"
                    "205:clickmsg:0:LocalPick,255:clickmsg:0:Cancel,315:clickmsg:0:VolUp"),
        )
        self.assertIsNotNone(ev)
        messages = [entry["msg"] for entry in ev["dispatch_log"]]
        self.assertIn("PickAccepted", messages)
        self.assertIn("PickCancelled", messages)
        self.assertNotIn("OnMediaError", messages)
        state = states_map(ev)
        self.assertFalse(state["st_picker_open"])
        self.assertEqual(state["st_current_file"], self.movie.name)
        self.assertGreater(state["st_current_time"], 0.5)
        self.assertGreater(proc.stderr.count("new frame presented"), 3)

    def test_rescan_discovers_new_file(self):
        make_rgb24_avi(self.library / "02.avi", nframes=150)
        with ThreadPoolExecutor(max_workers=1) as pool:
            player = pool.submit(run_ace_window, media_root=self.library, hold_ms=16000,
                                 script="130:clickmsg:0:Rescan,230:clickmsg:0:VolUp")
            # Wait until the first scan has selected and rendered 02.avi.
            while not player.done():
                frame = ImageGrab.grab(xdisplay=os.environ["DISPLAY"])
                if max(frame.getpixel((480, 365))) > 45:
                    self.movie.rename(self.library / "01.avi")
                    break
                time.sleep(0.12)
            _, ev = player.result()
        log = ev["dispatch_log"]
        index = next(i for i, entry in enumerate(log) if entry["msg"] == "Rescan")
        self.assertIn("02.avi", [dict(d["states"])["st_current_file"]
                                  for d in log[:index] if d["msg"] == "OnTime"])
        state = states_map(ev)
        self.assertEqual(state["st_item_count"], 2)
        self.assertEqual(state["st_current_file"], "01.avi")
        self.assertGreater(state["st_current_time"], 0.5)
        self.assertFalse(state["st_media_error"])

    def test_theme_during_playback(self):
        path = self.root / "evidence.json"
        env = dict(os.environ, AUTO_UI_EVIDENCE_PATH=str(path), AUTO_UI_HOLD_MS="16000",
                   AUTO_UI_SCRIPT="90:clickmsg:0:ToggleDarkMode,180:clickmsg:0:VolUp",
                   AUTO_UI_TICK_INTERVAL_MS="40", AUTO_UI_THEME="dark")
        with ThreadPoolExecutor(max_workers=1) as pool:
            player = pool.submit(subprocess.run,
                                 [sys.executable, REPO_ROOT / "play.py", self.movie],
                                 env=env, cwd=self.root, timeout=30, capture_output=True, text=True)
            colors = []
            while not player.done():
                img = ImageGrab.grab(xdisplay=os.environ["DISPLAY"])
                panel = img.getpixel((1120, 370))
                # Only sample after video has appeared. The 4:3 clip has
                # black bars in the wider viewport even in light mode.
                if max(img.getpixel((480, 365))) > 45 and panel != (0, 0, 0):
                    if not colors or colors[-1] != panel:
                        colors.append(panel)
                    self.assertEqual(img.getpixel((12, 370)), (0, 0, 0))
                time.sleep(0.12)
            result = player.result()
        self.assertEqual(result.returncode, 0, result.stderr)
        ev = json.loads(path.read_text(encoding="utf-8"))
        self.assertFalse(ev["errors"])
        self.assertEqual(states_map(ev)["st_current_file"], self.movie.name)
        self.assertEqual(colors, [(15, 15, 18), (255, 255, 255)])
        log = ev["dispatch_log"]
        pos = next(i for i, e in enumerate(log) if e["msg"] == "ToggleDarkMode")
        before = float(dict(log[pos]["states"])["st_current_time"])
        self.assertGreater(before, 0)
        self.assertGreater(states_map(ev)["st_current_time"], before)


if __name__ == "__main__":
    use_test_display()
    unittest.main()
