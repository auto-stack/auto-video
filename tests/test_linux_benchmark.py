"""Sanity checks for the counters and flash-to-tone measurement. No desktop needed."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from linux_benchmark import continuity_error, parse, save_report, summary
from sync_probe import report


class BenchmarkCounters(unittest.TestCase):
    def test_completed_measurement_does_not_hide_an_exit_failure(self):
        rows = [dict(wall=i, time=i, renderer="gpu-next") for i in range(10)]
        with TemporaryDirectory() as tmp, patch("builtins.print"):
            output = Path(tmp) / "auto.json"
            for sent, status in [(True, -11), (True, None), (False, 0), (True, 0)]:
                result = save_report(output, "auto", rows, None, 2, 9, False,
                                     shutdown=dict(wm_delete=sent, status=status))
                self.assertEqual(result, sent and status == 0)

    def test_vulkan_decoder_with_a_downloaded_frame_is_not_direct(self):
        row = parse("mpv", "MPV 2.1 0.001 vulkan 0 0 0 vulkan vulkan p010 gpu-next")
        rows = [dict(row, wall=i, time=i) for i in range(10)]
        with TemporaryDirectory() as tmp, patch("builtins.print"):
            output = Path(tmp) / "mpv.json"
            self.assertTrue(save_report(output, "mpv", rows, None, 2, 9, False, True))
            rows[5]["out_format"] = "p010"
            self.assertFalse(save_report(output, "mpv", rows, None, 2, 9, False, True))

    def test_automatic_texture_fallback_is_not_a_native_gpu_run(self):
        rows = [dict(wall=i, time=i, mapping="Pq", hwdec="nvdec-copy") for i in range(10)]
        with TemporaryDirectory() as tmp, patch("builtins.print"):
            output = Path(tmp) / "auto.json"
            self.assertFalse(save_report(output, "auto", rows, None, 2, 9, False))
            self.assertTrue(save_report(output, "texture", rows, None, 2, 9, False))

    def test_seeks_and_undersized_playback_invalidate_uhd_results(self):
        self.assertIn("powered down", continuity_error([dict(screen_on=False)], 15, True))
        self.assertIsNone(continuity_error([dict(screen_on=None)], 15, True))
        for state in (True, None):
            self.assertIn("sleeping", continuity_error([dict(screen_on=state, screen_off_test=True)], 15, True))
        self.assertIsNone(continuity_error([dict(screen_on=False, screen_off_test=True)], 15, True))
        rows = [dict(wall=10, time=9), dict(wall=11, time=34)]
        self.assertIn("clock", continuity_error(rows, 15, True))
        small = [dict(wall=17, time=16, surface=[3708, 2160])]
        self.assertIn("3708", continuity_error(small, 15, True))
        self.assertIsNone(continuity_error(small, 15, False))
        self.assertIsNone(continuity_error([dict(wall=17, time=16, surface=[3840, 2260])], 15, True))
        rows = [dict(wall=t, time=t, window_size=[w, 2160])
                for t, w in enumerate([3840, 3840, 1920, 3840])]
        self.assertIn("1920", continuity_error(rows, 1, True))

    def test_checkpoint_persists_insufficient_marker_coverage(self):
        rows = [dict(wall=t, time=t, hwdec=None) for t in range(20)]
        sync = dict(pairs=[], median_audio_minus_video_ms=None, p95_abs_ms=None,
                    window=dict(width=3840, height=2160))
        with TemporaryDirectory() as tmp, patch("builtins.print"):
            output = Path(tmp) / "vlc-19.json"
            self.assertFalse(save_report(output, "vlc", rows, sync, 2, 19, True, True))
            saved = json.loads(output.read_text())
            self.assertFalse(saved["direct_requested"])
            self.assertFalse(saved["marker_coverage_ok"])
            self.assertFalse(saved["passed"])
            self.assertTrue(saved["summary"]["reached_target"])

    def test_first_counter_after_warmup_is_not_steady_loss(self):
        samples = [
            dict(wall=i + 1, time=i, dropped=count, cpu=100, decoder=None, hwdec="no")
            for i, count in enumerate([0, 9, 12, 12, 12, 13])
        ]
        result = summary(samples, 2)
        self.assertEqual((result["startup_dropped"], result["dropped"], result["total_dropped"]),
                         (12, 1, 13))
        self.assertNotIn("decoder", result)
        self.assertEqual(result["cpu"]["n"], 4)

    def test_missing_clocks_do_not_imply_playback(self):
        self.assertIn("error", summary([dict(cpu=12)] * 20, 0))
        self.assertIsNone(parse("vlc", "0\n"))
        self.assertIsNone(parse("mpv", "MPV 1.2 0.0 nvdec-copy 3"))
        self.assertIsNone(parse("auto", '[auto-video] {"time":'))
        for stale in (15, None):
            frozen = [dict(wall=15, time=15)] + [dict(wall=t, time=stale) for t in range(16, 21)]
            self.assertIn("stalled", continuity_error(frozen, 15, False))
        coarse = [dict(wall=t, time=t // 2 * 2) for t in range(20)]
        self.assertIsNone(continuity_error(coarse, 3, False))

    def test_player_logs(self):
        vlc = parse("vlc", "| frames displayed : 60\n| frames lost : 1\n2\r\n")
        self.assertEqual((vlc["displayed"], vlc["dropped"], vlc["time"]), (60, 1, 2))
        mpv = parse("mpv", "MPV 1.9 0.0 no 0 0 0\rMPV 2.1 -0.003 nvdec-copy 2 0 0\r")
        self.assertEqual((mpv["hwdec"], mpv["dropped"]), ("nvdec-copy", 2))
        self.assertEqual(parse("auto", '[auto-video] {"time": 3}')["time"], 3)

    def test_missing_flash_is_preserved_and_audio_sign_is_correct(self):
        def pulses(times, high):
            for t in times:
                for dt, val in [(-0.002, 0), (0.002, high), (0.16, 0)]:
                    yield t + dt, val, t + dt

        sync = report(list(pulses([1, 3, 5, 7], True)), list(pulses([1, 5.01, 7.01], 200)), 0)
        self.assertEqual(sync["unmatched_beeps"], 1)
        self.assertEqual(len(sync["pairs"]), 2)
        self.assertEqual(sync["median_audio_minus_video_ms"], -10)
        self.assertEqual(sync["p95_abs_ms"], 10)


if __name__ == "__main__":
    unittest.main()
