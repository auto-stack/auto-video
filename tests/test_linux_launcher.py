"""Verify GPU selection, HDR signaling and recovery from failed presentation."""
import argparse
import io
import os
from pathlib import Path
import signal
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import play


class LinuxOutput(unittest.TestCase):
    def configure(self, renderer=None, hwdec=None, hdr=None):
        args = argparse.Namespace(renderer=renderer, hwdec=hwdec, hdr=hdr)
        env = {"AUTO_VIDEO_NATIVE_HINT": "1"}  # stale flags must not override this probe
        with patch.object(sys, "platform", "linux"), patch.object(sys, "stderr"):
            play.configure_output(args, env, argparse.ArgumentParser())
        return env

    def test_safe_default_and_direct_selection(self):
        self.assertEqual(self.configure(), {"AUTO_VIDEO_HWDEC": "auto-copy"})
        self.assertEqual(self.configure(hwdec="vulkan")["AUTO_VIDEO_RENDERER"], "gpu-next")
        with self.assertRaises(SystemExit):
            self.configure(renderer="texture", hwdec="vulkan")
        with self.assertRaises(SystemExit):
            self.configure(renderer="texture", hdr="native")

    def test_screen_off_is_explicit_and_respects_existing_presentation_setting(self):
        args = argparse.Namespace(hwdec="vulkan", renderer=None, hdr=None)
        self.assertNotIn("ICED_PRESENT_MODE", self.configure(hwdec="vulkan"))
        with patch.object(sys, "platform", "linux"):
            env = {"AUTO_VIDEO_SCREEN_OFF": "1"}
            play.configure_output(args, env, argparse.ArgumentParser())
            self.assertEqual(env["ICED_PRESENT_MODE"], "no_vsync")
            env["ICED_PRESENT_MODE"] = "fifo"
            play.configure_output(args, env, argparse.ArgumentParser())
            self.assertEqual(env["ICED_PRESENT_MODE"], "fifo")

    @patch("tools.linux_hdr_probe.probe")
    def test_only_confirmed_x11_candidate_can_enable_hint(self, probe):
        for session, candidate, expected in (
                ("x11", True, True), ("x11", None, False),
                ("x11", False, False), ("wayland", True, False)):
            with self.subTest(session=session, candidate=candidate):
                probe.return_value = {"session": session, "native_hdr_candidate": candidate}
                env = self.configure(hdr="native")
                self.assertEqual("AUTO_VIDEO_NATIVE_HINT" in env, expected)
                self.assertEqual(env["AUTO_VIDEO_HWDEC"], "vulkan" if expected else "auto-copy")
                self.assertEqual(env["AUTO_VIDEO_RENDERER"], "gpu-next")


class SurfaceRecovery(unittest.TestCase):
    @patch("play.time.monotonic")
    @patch("play.subprocess.Popen")
    def test_segfault_recovery_requires_early_surface_diagnostic(self, popen, clock):
        child = popen.return_value.__enter__.return_value
        child.wait.return_value = -signal.SIGSEGV
        configure = b"In Surface::configure\n"
        invalid = b"Invalid surface\n"
        for diagnostic, elapsed, retry in (
                (configure + invalid, 2, True), (configure + invalid, 20, False),
                (invalid, 2, False), (configure, 2, False), (b"", 2, False)):
            with self.subTest(diagnostic=diagnostic, elapsed=elapsed), patch.object(sys, "stderr", buffer=io.BytesIO()):
                child.stderr = io.BytesIO(diagnostic)
                clock.side_effect = [0, elapsed]
                result = play.try_native_surface(["tool"], {})
                self.assertEqual(result, None if retry else -signal.SIGSEGV)

    def test_only_specific_early_failure_triggers_a_retry(self):
        error = "Surface is not configured for presentation"
        exhausted = "[auto-video] wgpu-surface-failed"
        for line, status, expected in ((error, 101, None), (error, 0, 0),
                                       (exhausted, 78, None), (exhausted, 1, 1), ("other", 78, 78),
                                       ("other panic", 101, 101), (error, 139, 139)):
            with self.subTest(line=line, status=status), patch.object(sys, "stderr", buffer=io.BytesIO()):
                cmd = [sys.executable, "-c", f"import sys; print({line!r}, file=sys.stderr); sys.exit({status})"]
                self.assertEqual(play.try_native_surface(cmd, dict(os.environ)), expected)

    @patch("play.os.chdir")
    @patch("play.os.execve")
    @patch.object(play.Path, "exists", return_value=True)
    @patch.object(play.Path, "glob", return_value=iter([Path("/example/lvp_icd.json")]))
    @patch("play.try_native_surface", return_value=None)
    def test_recovery_preserves_decode_options_and_respects_overrides(self, native, glob, exists, execute, cd):
        cmd = ["tool", "--run"]
        env = dict(XDG_SESSION_TYPE="x11", AUTO_VIDEO_HWDEC="nvdec-copy")
        with patch.object(sys, "stderr"):
            play.linux_launch(cmd, env.copy())
        native.assert_called_once()
        execute.assert_called_once_with("tool", cmd, dict(env, VK_DRIVER_FILES="/example/lvp_icd.json"))
        execute.reset_mock()
        glob.return_value = iter([Path("/example/lvp_icd.json")])
        with patch.object(sys, "stderr"):
            play.linux_launch(cmd, dict(env, AUTO_VIDEO_HWDEC="vulkan", AUTO_VIDEO_NATIVE_HINT="1"))
        execute.assert_called_once_with("tool", cmd, dict(env, VK_DRIVER_FILES="/example/lvp_icd.json",
                                                        AUTO_VIDEO_HWDEC="auto-copy", AUTO_VIDEO_HDR="auto"))
        for key in ("VK_DRIVER_FILES", "VK_ICD_FILENAMES", "WGPU_BACKEND", "AUTO_VIDEO_METRICS"):
            native.reset_mock()
            execute.reset_mock()
            explicit = {**env, key: "1"}
            play.linux_launch(cmd, explicit.copy())
            native.assert_not_called()
            execute.assert_called_once_with("tool", cmd, explicit)


if __name__ == "__main__":
    unittest.main()
