"""Permanent ACE acceptance suite for 030-video-player (auto-video, PLAN-064 B-A20).

Exercises the real `auto-ui-tool --internal-vm-exec-ace` package lane with the
checked loopback media proxy (`/api/media/scan` + `/api/media/stream/:id`) and
real `libmpv-2.dll` decoding (no mocked playback, no legacy VM fallback).

Fixed command:
  AUTO_UI_TOOL_BIN=<candidate>/auto-ui-tool.exe \
  AUTO_MPV_LIB=D:/autostack/tools/mpv/libmpv-2.dll \
  python -m unittest discover -s tests -p ace_acceptance.py -v
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import struct
import subprocess
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_ENTRY = REPO_ROOT / "src" / "front" / "app.at"


def resolve_tool_bin() -> pathlib.Path:
    raw = os.environ.get("AUTO_UI_TOOL_BIN", "").strip()
    if raw:
        p = pathlib.Path(raw)
        if p.is_file():
            return p
        raise FileNotFoundError(f"AUTO_UI_TOOL_BIN not found: {p}")
    for candidate in (
        REPO_ROOT.parent / "auto-ui" / "target" / "debug" / "auto-ui-tool.exe",
        REPO_ROOT.parent / "auto-ui" / "target" / "debug" / "auto-ui-tool",
    ):
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        "Set AUTO_UI_TOOL_BIN to a prebuilt ACE-capable auto-ui-tool binary "
        "(no implicit cargo build inside acceptance tests)."
    )


def resolve_mpv_lib() -> pathlib.Path:
    raw = os.environ.get("AUTO_MPV_LIB", "").strip()
    if raw:
        p = pathlib.Path(raw)
        if p.is_file():
            return p
        raise FileNotFoundError(f"AUTO_MPV_LIB not found: {p}")
    for candidate in (
        REPO_ROOT.parent / "tools" / "mpv" / "libmpv-2.dll",
        REPO_ROOT.parent / "auto-ui" / "tools" / "mpv" / "libmpv-2.dll",
    ):
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        "Set AUTO_MPV_LIB to libmpv-2.dll for real media decoding acceptance."
    )


def make_rgb24_avi(
    path: pathlib.Path,
    *,
    width: int = 64,
    height: int = 48,
    fps: int = 10,
    nframes: int = 30,
) -> None:
    """Write a minimal valid uncompressed RGB24 RIFF AVI with idx1 seek index."""
    frame_size = width * height * 3
    frames = [
        bytes([(60 + i * 7) % 256, (255 - i * 4) % 256, (i * 5) % 256])
        * (width * height)
        for i in range(nframes)
    ]

    def chunk(tag: bytes, data: bytes) -> bytes:
        pad = b"\x00" if (len(data) & 1) else b""
        return tag + struct.pack("<I", len(data)) + data + pad

    def list_chunk(list_type: bytes, body: bytes) -> bytes:
        return b"LIST" + struct.pack("<I", len(body) + 4) + list_type + body

    us_per_frame = 1_000_000 // fps
    avih = struct.pack(
        "<14I",
        us_per_frame,
        frame_size * fps,
        0,
        0x10,  # AVIF_HASINDEX
        nframes,
        0,
        1,
        frame_size,
        width,
        height,
        0,
        0,
        0,
        0,
    )
    strh = struct.pack(
        "<4s4sIHHIIIIIIIIhhhh",
        b"vids",
        b"DIB ",
        0,
        0,
        0,
        0,
        1,
        fps,
        0,
        nframes,
        frame_size,
        0xFFFFFFFF,
        0,
        0,
        0,
        width,
        height,
    )
    strf = struct.pack(
        "<IiiHHIIiiII",
        40,
        width,
        height,
        1,
        24,
        0,
        frame_size,
        0,
        0,
        0,
        0,
    )
    hdrl = list_chunk(
        b"hdrl",
        chunk(b"avih", avih)
        + list_chunk(b"strl", chunk(b"strh", strh) + chunk(b"strf", strf)),
    )
    movi_body = bytearray()
    idx1_body = bytearray()
    offset = 4
    for frame in frames:
        c = chunk(b"00db", frame)
        idx1_body += struct.pack("<4sIII", b"00db", 0x10, offset, len(frame))
        movi_body += c
        offset += len(c)
    riff_body = (
        b"AVI "
        + hdrl
        + list_chunk(b"movi", bytes(movi_body))
        + chunk(b"idx1", bytes(idx1_body))
    )
    path.write_bytes(b"RIFF" + struct.pack("<I", len(riff_body)) + riff_body)


def states_map(ev: dict, session_idx: int = 0, instance: int = 0) -> dict:
    session = ev["sessions"][session_idx]
    return dict(session["package_states"][instance])


def run_ace_window(
    *,
    media_root: pathlib.Path,
    script: str = "",
    hold_ms: int = 8000,
    min_frames: int = 12,
    tick_ms: int = 40,
    instances: int = 1,
    engine: str = "ace",
    with_mpv: bool = True,
    expect_ok: bool = True,
) -> tuple[subprocess.CompletedProcess[str], dict | None]:
    tool = resolve_tool_bin()
    tmp_dir = pathlib.Path(tempfile.mkdtemp(prefix="auto-video-ace-"))
    ev_path = tmp_dir / "evidence.json"
    try:
        env = os.environ.copy()
        env["AUTO_UI_ENGINE"] = engine
        env["AUTO_MEDIA_ROOT"] = str(media_root)
        env["P115_MEDIA_DIAG"] = "1"
        env["AUTO_UI_EVIDENCE_PATH"] = str(ev_path)
        env["AUTO_UI_HOLD_MS"] = str(hold_ms)
        env["AUTO_UI_MIN_FRAMES"] = str(min_frames)
        env["AUTO_UI_TICK_INTERVAL_MS"] = str(tick_ms)
        env["AUTO_UI_INSTANCES"] = str(instances)
        if script:
            env["AUTO_UI_SCRIPT"] = script
        else:
            env.pop("AUTO_UI_SCRIPT", None)
        if with_mpv:
            env["AUTO_MPV_LIB"] = str(resolve_mpv_lib())
        else:
            env.pop("AUTO_MPV_LIB", None)

        res = subprocess.run(
            [str(tool), "--internal-vm-exec-ace", str(APP_ENTRY)],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        ev = (
            json.loads(ev_path.read_text(encoding="utf-8"))
            if ev_path.is_file()
            else None
        )
        if expect_ok:
            if res.returncode != 0:
                raise AssertionError(
                    f"auto-ui-tool exited {res.returncode}\nstderr:\n{res.stderr}"
                )
            if ev is None:
                raise AssertionError(
                    f"evidence file missing\nstderr:\n{res.stderr}"
                )
            if ev.get("engine") != "package":
                raise AssertionError(f"expected engine=='package', got {ev.get('engine')!r}")
            if ev.get("errors"):
                raise AssertionError(f"unexpected ACE errors: {ev['errors']!r}")
        return res, ev
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


class VideoPlayerAceAcceptanceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="auto-video-media-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def test_01_play_seek_pause_and_close_releases_mpv(self) -> None:
        """Real libmpv playback, duration/time uplink, SeekFraction jump, pause hold, and teardown."""
        make_rgb24_avi(self.tmp / "01_main.avi", nframes=50)  # 5.0s
        res, ev = run_ace_window(
            media_root=self.tmp,
            script="75:send:0:SeekFraction:0.6,105:clickmsg:0:TogglePlay",
            hold_ms=9500,
            min_frames=25,
            tick_ms=40,
        )
        assert ev is not None
        st = states_map(ev)
        self.assertEqual(st["st_item_count"], 1)
        self.assertEqual(st["st_current_title"], "01_main")
        self.assertAlmostEqual(st["st_duration"], 5.0, places=1)
        self.assertAlmostEqual(st["st_seek_target"], 3.0, places=1)
        self.assertFalse(st["st_is_playing"])
        self.assertEqual(st["st_status_text"], "已暂停")
        self.assertEqual(st["st_media_error"], "")
        self.assertGreaterEqual(st["st_current_time"], 2.9)
        self.assertIn(
            "[ace-desktop] media proxy for `video-player` at http://127.0.0.1:",
            res.stderr,
        )
        self.assertIn("[p115 media] mpv engine created", res.stderr)
        self.assertGreaterEqual(
            res.stderr.count("[p115 media] new frame presented"), 3
        )
        # Every created libmpv engine must be destroyed on window close (zero leaked decode/audio contexts).
        created = res.stderr.count("[p115 media] mpv engine created")
        dropped = res.stderr.count("[p115 media] mpv engine dropped (terminate_destroy)")
        self.assertGreaterEqual(created, 1)
        self.assertEqual(created, dropped, f"leaked mpv engines: created={created}, dropped={dropped}")

        # Verify dispatch order: OnDuration -> SeekFraction -> real mpv OnTime >= 2.9s -> TogglePlay -> OnPlayState(false).
        log = [(d["msg"], dict(d["states"])) for d in ev["dispatch_log"]]
        msgs = [m for m, _ in log]
        self.assertIn("OnDuration", msgs)
        self.assertIn("SeekFraction", msgs)
        self.assertIn("TogglePlay", msgs)
        self.assertIn("OnPlayState", msgs)
        dur_idx = msgs.index("OnDuration")
        seek_idx = msgs.index("SeekFraction")
        pause_idx = msgs.index("TogglePlay")
        self.assertLess(dur_idx, seek_idx, f"OnDuration must precede SeekFraction: {msgs}")
        self.assertLess(seek_idx, pause_idx, f"SeekFraction must precede TogglePlay: {msgs}")
        post_seek_times = [
            float(s["st_current_time"])
            for m, s in log[seek_idx + 1 :]
            if m == "OnTime"
        ]
        self.assertTrue(
            any(t >= 2.9 for t in post_seek_times),
            f"expected real mpv OnTime >= 2.9s after seek, got {post_seek_times}",
        )

    def test_02_playback_end_triggers_onended_and_auto_next(self) -> None:
        """Short real clip plays to EOF, fires OnEnded, and auto-advances to the next clip."""
        make_rgb24_avi(self.tmp / "01_short.avi", nframes=8)  # 0.8s
        make_rgb24_avi(self.tmp / "02_second.avi", nframes=20)  # 2.0s
        res, ev = run_ace_window(
            media_root=self.tmp,
            script="",
            hold_ms=8000,
            min_frames=22,
            tick_ms=60,
        )
        assert ev is not None
        msgs = [d["msg"] for d in ev["dispatch_log"]]
        self.assertIn("OnDuration", msgs)
        self.assertIn("OnEnded", msgs, f"expected OnEnded in dispatch_log, got {msgs}")
        ended_entry = next(d for d in ev["dispatch_log"] if d["msg"] == "OnEnded")
        ended_states = dict(ended_entry["states"])
        self.assertEqual(ended_states["st_current_index"], "1")
        self.assertEqual(ended_states["st_current_title"], "02_second")
        self.assertIn(
            "[p115 media] mpv engine dropped (terminate_destroy)", res.stderr
        )

    def test_03_corrupt_media_surfaces_honest_media_error(self) -> None:
        """Corrupt video file triggers real libmpv OnMediaError with explicit error text."""
        (self.tmp / "01_corrupt.mp4").write_bytes(b"not-a-valid-mp4-container")
        res, ev = run_ace_window(
            media_root=self.tmp,
            script="",
            hold_ms=7000,
            min_frames=14,
            tick_ms=60,
        )
        assert ev is not None
        st = states_map(ev)
        self.assertEqual(st["st_current_title"], "01_corrupt")
        self.assertFalse(st["st_is_playing"])
        self.assertEqual(st["st_status_text"], "播放失败")
        self.assertIn("无法播放该媒体", st["st_media_error"])
        self.assertIn(
            "[p115 media] mpv engine dropped (terminate_destroy)", res.stderr
        )

    def test_04_controls_volume_mute_rate_playlist_and_theme_toggle(self) -> None:
        """Volume, mute, playback rate, Next/Prev cycling, playlist & theme toggle."""
        make_rgb24_avi(self.tmp / "01_alpha.avi", nframes=20)
        make_rgb24_avi(self.tmp / "02_beta.avi", nframes=20)
        res, ev = run_ace_window(
            media_root=self.tmp,
            script=(
                "2:clickmsg:0:VolUp,"
                "3:clickmsg:0:VolUp,"
                "4:clickmsg:0:VolDown,"
                "5:clickmsg:0:ToggleMute,"
                "6:clickmsg:0:RateUp,"
                "7:clickmsg:0:Next,"
                "8:clickmsg:0:ToggleDarkMode,"
                "9:clickmsg:0:TogglePlaylist"
            ),
            hold_ms=6000,
            min_frames=12,
            tick_ms=40,
        )
        assert ev is not None
        st = states_map(ev)
        self.assertEqual(st["st_item_count"], 2)
        self.assertEqual(st["st_current_index"], 1)
        self.assertEqual(st["st_current_title"], "02_beta")
        self.assertEqual(st["st_volume"], 85)
        self.assertEqual(st["st_volume_label"], "85%")
        self.assertTrue(st["st_is_muted"])
        self.assertAlmostEqual(st["st_playback_rate"], 1.25, places=2)
        self.assertEqual(st["st_rate_label"], "1.25x")
        self.assertFalse(st["dark_mode"])
        self.assertFalse(st["st_show_playlist"])
        self.assertIn(
            "[p115 media] mpv engine dropped (terminate_destroy)", res.stderr
        )

    def test_05_empty_media_root_honest_empty_state(self) -> None:
        """Empty AUTO_MEDIA_ROOT shows honest empty library state without crash."""
        _, ev = run_ace_window(
            media_root=self.tmp,
            script="",
            hold_ms=4000,
            min_frames=6,
            tick_ms=40,
        )
        assert ev is not None
        st = states_map(ev)
        self.assertEqual(st["st_item_count"], 0)
        self.assertFalse(st["st_has_current"])
        self.assertEqual(st["st_current_title"], "媒体库为空")
        self.assertIn("媒体库为空", st["st_status_text"])

    def test_06_dual_instance_state_isolation(self) -> None:
        """Two mounted instances keep independent playback/volume/selection state."""
        make_rgb24_avi(self.tmp / "01_one.avi", nframes=20)
        make_rgb24_avi(self.tmp / "02_two.avi", nframes=20)
        res, ev = run_ace_window(
            media_root=self.tmp,
            instances=2,
            script="4:clickmsg:0:VolUp,5:clickmsg:0:Next,6:clickmsg:1:ToggleMute",
            hold_ms=6500,
            min_frames=16,
            tick_ms=40,
        )
        assert ev is not None
        st0 = states_map(ev, instance=0)
        st1 = states_map(ev, instance=1)
        self.assertEqual(st0["st_volume"], 85)
        self.assertEqual(st0["st_current_index"], 1)
        self.assertFalse(st0["st_is_muted"])
        self.assertEqual(st1["st_volume"], 80)
        self.assertEqual(st1["st_current_index"], 0)
        self.assertTrue(st1["st_is_muted"])
        created = res.stderr.count("[p115 media] mpv engine created")
        dropped = res.stderr.count("[p115 media] mpv engine dropped (terminate_destroy)")
        self.assertEqual(created, dropped, f"leaked mpv engines: created={created}, dropped={dropped}")

    def test_07_close_late_drop_and_reopen_lifecycle(self) -> None:
        """Session close drops late input, reopens with fresh generation, and resets state."""
        res, ev = run_ace_window(
            media_root=self.tmp,
            script="1:clickmsg:0:VolUp,80:close,81:late,82:reopen",
            hold_ms=6500,
            min_frames=10,
            tick_ms=20,
            with_mpv=False,
        )
        assert ev is not None
        sessions = ev["sessions"]
        self.assertGreaterEqual(len(sessions), 2)
        s0, s1 = sessions[0], sessions[1]
        self.assertTrue(s0["closed"])
        self.assertGreaterEqual(s0["applies"], 1)
        self.assertGreaterEqual(s0["late_dropped"], 1)
        self.assertFalse(s1["closed"])
        self.assertGreater(s1["generation"], s0["generation"])
        # Pre-close VolUp raised volume to 85; reopened session resets cleanly to 80.
        vol_dispatches = [
            dict(d["states"])["st_volume"]
            for d in ev["dispatch_log"]
            if d["msg"] == "VolUp"
        ]
        self.assertEqual(vol_dispatches, ["85"])
        self.assertEqual(states_map(ev, session_idx=1)["st_volume"], 80)

    def test_08_legacy_vm_engine_is_refused(self) -> None:
        """Negative check: AUTO_UI_ENGINE=vm on ACE entry must fail without fallback."""
        res, ev = run_ace_window(
            media_root=self.tmp,
            engine="vm",
            expect_ok=False,
            hold_ms=3000,
            min_frames=4,
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertIsNone(ev)


if __name__ == "__main__":
    unittest.main()
