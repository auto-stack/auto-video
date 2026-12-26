"""Check libmpv color metadata and ACE texture mapping on a private Linux display."""

from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest

from ace_acceptance import run_ace_window, states_map
from linux_audio import capture_audio
from linux_display import use_test_display
from linux_playback import CASES, make_clip


class LinuxHdr(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix="auto-video-hdr-")
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.empty = cls.root / "empty"
        cls.empty.mkdir()
        # Reuse the matrix's Main 10 encoder and ffprobe checks. The bars
        # exercise stream signaling only. Pixel accuracy is tested separately.
        base = CASES["hevc"]
        for name, trc, primaries, matrix in (
            ("pq", "smpte2084", "bt2020", "bt2020nc"),
            ("hlg", "arib-std-b67", "bt2020", "bt2020nc"),
            ("sdr", "bt709", "bt709", "bt709"),
        ):
            tags = f" -color_trc {trc} -color_primaries {primaries} -colorspace {matrix}"
            make_clip(cls.root / f"{name}.mkv", replace(base, size="320x180", options=base.options + tags))

    def check_mapping(self, source, expected, mode="auto"):
        movie = self.root / f"{source}.mkv"
        with capture_audio() as capture:
            proc, evidence = run_ace_window(
                media_root=self.empty, hold_ms=16500, script="130:clickmsg:0:VolUp",
                extra_env={**capture.env, "AUTO_OPEN_PATH": str(movie),
                           "AUTO_VIDEO_RENDERER": "texture", "AUTO_VIDEO_HWDEC": "no",
                           "AUTO_VIDEO_HDR": mode, "AUTO_VIDEO_METRICS": "1"},
            )
        state = states_map(evidence)
        self.assertEqual(state["st_current_file"], movie.name)
        self.assertFalse(state["st_media_error"])
        prefix = "[auto-video] "
        samples = [json.loads(line[len(prefix):]) for line in proc.stderr.splitlines()
                   if line.startswith(prefix + "{")]
        # Ignore initial samples taken before libmpv reports video parameters.
        playing = [s for s in samples if (s["time"] or 0) >= 0.25 and s["submitted"] >= 3]
        self.assertTrue(playing, f"No active texture sample: {samples[-3:]}")
        for sample in playing:
            self.assertEqual(sample["hwdec"], "no")
            self.assertEqual(sample["render_errors"], 0)
            if source == "sdr":
                self.assertEqual(sample["primaries"], "bt.709")
                self.assertIn(sample["gamma"], ("bt.1886", "bt.709"))
            else:
                self.assertEqual(sample["primaries"], "bt.2020")
                self.assertEqual(sample["gamma"], source)
            self.assertEqual(sample["mapping"], expected)

    def test_pq(self):
        self.check_mapping("pq", "Pq")

    def test_hlg(self):
        self.check_mapping("hlg", "Hlg")

    def test_sdr_bypasses_tone_mapping(self):
        self.check_mapping("sdr", "Sdr")

    def test_hdr_off_preserves_input_tags(self):
        self.check_mapping("pq", "Sdr", mode="off")


if __name__ == "__main__":
    use_test_display()
    unittest.main()
