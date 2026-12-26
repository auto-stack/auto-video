"""Verify comparison and export using small synthetic benchmark reports."""
import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from linux_benchmark import save_report
from linux_rounds import main


class LinuxRounds(unittest.TestCase):
    def test_ui_counters_exclude_warmup_and_follow_media_clock(self):
        path = self.record("r1-auto").with_suffix(".log")
        with path.open("w") as log:
            for t in (0, 3, 7, 11):
                print("[auto-video]", json.dumps(dict(time=t)), file=log)
                print("[auto-video-ui]", json.dumps(dict(wall_s=t + 1, events=t * t, views=t * 2,
                      view_ms=t * 3, layouts=t, draws=t, polls=t, progress=t, inline_progress=t)), file=log)
        result = self.compare(1, "--players", "auto")
        rates = result["runs"]["r1-auto"]["ui"]["per_s"]
        self.assertEqual((rates["events"], rates["views"], rates["view_ms"]), (10, 2, 3))
        self.assertEqual(rates["inline_progress"], 1)

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.args = [work.name, "--output", str(self.root / "result"), "--warmup", "2"]

    def record(self, folder, cpu=5, checkpoint=False):
        player = folder.split("-")[1]
        target = 8 if checkpoint else 10
        file = self.root / folder / (f"{player}-8.json" if checkpoint else f"{player}.json")
        file.parent.mkdir(exist_ok=True)
        (file.parent / "baseline.json").write_text("[]")
        rows = [dict(wall=t + 1, time=t, cpu=cpu, dropped=int(t > 0), window_size=[3840, 2160])
                for t in range(target + 1)]
        if player != "vlc":
            for row in rows:
                row.update(hwdec="vulkan", video_format="vulkan", out_format="vulkan", renderer="gpu-next")
        pairs = [dict(flash_s=t, beep_s=t + 0.01, audio_minus_video_ms=10) for t in range(1, target, 2)]
        sync = dict(window=dict(width=3840, height=2160), pairs=pairs[1:], first_pair_excluded=pairs[0],
                    flash_count=len(pairs), beep_count=len(pairs), unmatched_flashes=0, unmatched_beeps=0,
                    median_audio_minus_video_ms=10, p95_abs_ms=10)
        with patch("builtins.print"):
            self.assertTrue(save_report(file, player, rows, sync, 2, target, True, True))
        return file

    def compare(self, rounds, *options, expected=0):
        args = self.args + ["--rounds", str(rounds)]
        if "--checkpoint" not in options:
            args += ["--seconds", "10"]
        with patch("builtins.print"):
            self.assertEqual(main([*args, *options]), expected)
        return json.loads((self.root / "result.json").read_text())

    def test_only_complete_rounds_contribute_to_matched_means(self):
        for player in ("auto", "mpv", "vlc"):
            self.record("r1-" + player)
        self.record("r2-auto", 15)
        self.record("r2-mpv")
        self.record("r2-vlc", checkpoint=True)
        self.record("r2-vlc-next")
        data = self.compare(2, expected=1)
        self.assertEqual(data["complete_rounds"], [1])
        self.assertIn("r2-vlc", data["rejected"])
        self.assertEqual(data["matched"]["auto"]["cpu"]["mean"], 5)
        data = self.compare(2, "--retry", "r2-vlc=r2-vlc-next")
        self.assertEqual(data["runs"]["r2-vlc"]["source"], "r2-vlc-next")
        self.assertEqual(data["matched"]["auto"]["cpu"], dict(mean=10, min=5, max=15, n=2))
        self.assertNotIn("gpu", data["matched"]["vlc"])
        self.assertEqual(data["matched"]["mpv"]["startup_dropped"], 2)
        self.assertEqual(data["matched"]["mpv"]["dropped"], 0)

    def test_snapshots_require_opt_in_and_export_each_marker_once(self):
        self.record("r1-auto", checkpoint=True)
        data = self.compare(1, "--players", "auto", "--checkpoint", "8")
        self.assertEqual(data["target_s"], 8)
        with (self.root / "result-sync.csv").open() as file:
            markers = list(csv.DictReader(file))
        self.assertEqual([m["excluded_first"] for m in markers], ["1", "0", "0", "0"])
        with (self.root / "result-samples.csv").open() as file:
            rows = list(csv.DictReader(file))
        self.assertEqual(len(rows), 9)
        self.assertEqual(rows[0]["gpu"], "")

    def test_excludes_other_display_profiles_even_at_matching_resolution(self):
        self.record("r1-mpv")
        result = self.compare(1, "--players", "mpv", "--screen-off", expected=1)
        self.assertIn("display power", result["rejected"]["r1-mpv"]["reason"])

    def test_failed_or_inconsistent_runs_are_excluded(self):
        for folder in ("r1-auto", "r1-vlc", "r1-mpv"):
            file = self.record(folder)
            data = json.loads(file.read_text())
            if folder == "r1-auto":
                data["samples"][4]["cpu"] = 80
            elif folder == "r1-vlc":
                data["sync"]["p95_abs_ms"] = 1
            else:
                data["passed"] = False
            file.write_text(json.dumps(data))
        result = self.compare(1, expected=1)
        self.assertEqual(len(result["rejected"]), 3)
        self.assertEqual(result["matched"], {})

    def test_retry_cannot_reuse_another_round(self):
        with patch("sys.stderr"), self.assertRaises(SystemExit):
            self.compare(2, "--retry", "r1-auto=r2-auto")
        self.record("r1-auto")
        (self.root / "r2-auto").symlink_to(self.root / "r1-auto")
        self.assertIn("r2-auto", self.compare(2, "--players", "auto", expected=1)["rejected"])


if __name__ == "__main__":
    unittest.main()
