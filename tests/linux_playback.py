"""Real Linux ACE playback matrix. Run python3 tests/linux_playback.py [h264 hevc ...]."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from PIL import ImageChops, ImageGrab

from linux_display import use_test_display
from ace_acceptance import run_ace_window, states_map
from linux_audio import capture_audio


@dataclass(frozen=True)
class Clip:
    ext: str
    video: str
    audio: str
    options: str = ""
    size: str = "640x360"
    direct: bool = False


CASES = {
    "h264": Clip("mp4", "h264", "aac", "-preset ultrafast", "1920x1080"),
    "m4v": Clip("m4v", "mpeg4", "aac", "-f mp4"),
    "hevc": Clip("mkv", "hevc", "eac3", "-preset ultrafast -pix_fmt yuv420p10le "
                 "-profile:v main10 -x265-params log-level=error:pools=4"),
    "vp8": Clip("webm", "vp8", "vorbis", "-deadline realtime -cpu-used 8"),
    "vp9": Clip("webm", "vp9", "opus", "-deadline realtime -cpu-used 8"),
    "av1": Clip("mkv", "av1", "opus", "-usage realtime -cpu-used 8"),
    "prores": Clip("mov", "prores", "pcm_s16le", "-profile:v 0 -pix_fmt yuv422p10le"),
    "avi": Clip("avi", "mpeg4", "mp3"),
    "4k": Clip("mp4", "h264", "aac", "-preset ultrafast", "3840x2160"),
    "ts": Clip("ts", "mpeg2video", "mp2", direct=True),
    "flv": Clip("flv", "flv1", "mp3", "-ar 44100", direct=True),
    "wmv": Clip("wmv", "wmv2", "wmav2", direct=True),
}
ENCODERS = {
    "h264": "libx264", "hevc": "libx265", "vp8": "libvpx", "vp9": "libvpx-vp9",
    "av1": "libaom-av1", "flv1": "flv", "vorbis": "libvorbis", "opus": "libopus",
    "mp3": "libmp3lame",
}


def make_clip(path: Path, clip: Clip):
    subprocess.run([
        "ffmpeg", "-nostdin", "-loglevel", "error",
        "-f", "lavfi", "-i", f"testsrc2=size={clip.size}:rate=25",
        "-f", "lavfi", "-i", "sine=frequency=997:sample_rate=48000",
        "-t", "5", "-threads:v", "4", "-c:v", ENCODERS.get(clip.video, clip.video),
        "-ac", "2", "-c:a", ENCODERS.get(clip.audio, clip.audio), *clip.options.split(), path,
    ], check=True, timeout=90)
    streams = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_streams", "-of", "json", path,
    ], timeout=10))["streams"]
    video = next(s for s in streams if s["codec_type"] == "video")
    audio = next(s for s in streams if s["codec_type"] == "audio")
    actual = (video["codec_name"], audio["codec_name"], f'{video["width"]}x{video["height"]}')
    if actual != (clip.video, clip.audio, clip.size):
        raise AssertionError(f"unexpected fixture streams {actual}")
    if clip.video == "hevc" and video["profile"] != "Main 10":
        raise AssertionError(f'unexpected HEVC profile {video["profile"]}')


def sample_screen(future) -> int:
    # Exclude the title, playlist and clock. A changing OSD over black must fail.
    first = None
    changes = 0
    while not future.done():
        frame = ImageGrab.grab(bbox=(0, 240, 960, 560), xdisplay=os.environ["DISPLAY"])
        tile = frame.resize((96, 32))
        colors = Counter(tuple(c > 160 for c in pixel) for pixel in tile.getdata())
        if all(colors[color] > 100 for color in (
            (1, 0, 0), (0, 1, 0), (1, 1, 0), (0, 0, 1), (1, 0, 1), (0, 1, 1)
        )):
            if first is None:
                first = tile
            elif sum(ImageChops.difference(first, tile).convert("L").histogram()[45:]) > 30:
                changes += 1
                first = tile
        time.sleep(0.1)
    return changes


def verify(name: str, clip: Clip, root: Path, full: bool):
    library = root / "library"
    library.mkdir()
    path = (root if clip.direct else library) / f"{name}.{clip.ext}"
    make_clip(path, clip)
    with capture_audio() as capture, ThreadPoolExecutor(max_workers=1) as pool:
        env = {**capture.env, "AUTO_OPEN_PATH": str(path) if clip.direct else ""}
        end_tick = 400 if full else 65
        future = pool.submit(run_ace_window, media_root=library, script=f"{end_tick}:clickmsg:0:VolUp",
                             hold_ms=24000, extra_env=env)
        changes = sample_screen(future)
        result, evidence = future.result()
    state = states_map(evidence)
    log = evidence["dispatch_log"]
    end = next((i for i, d in enumerate(log) if d["msg"] == "OnEnded"), None)
    times = [float(dict(d["states"])["st_current_time"]) for d in log[:end] if d["msg"] == "OnTime"]
    duration = state["st_duration"]
    if state["st_media_error"] or any(d["msg"] == "OnMediaError" for d in log):
        raise AssertionError(f'media error {state["st_media_error"]}')
    if state["st_current_file"] != path.name or abs(duration - 5) > 0.15:
        raise AssertionError(f'unexpected file or duration {state["st_current_file"]} {duration}')
    if len(times) < 3 or times != sorted(times) or times[-1] - times[0] < 0.5:
        raise AssertionError(f"playback clock did not advance normally {times}")
    if full and (end is None or times[-1] < duration - 0.6):
        raise AssertionError(f"expected EOF near {duration}s, got {end=} at {times[-1]}s")
    created = result.stderr.count("[p115 media] mpv engine created")
    dropped = result.stderr.count("[p115 media] mpv engine dropped (terminate_destroy)")
    presented = result.stderr.count("[p115 media] new frame presented")
    if not created or created != dropped or presented < 3 or changes < 2:
        raise AssertionError(f"{created=} {dropped=} {presented=} {changes=}")
    audio = capture.assert_tone()
    print(f"PASS {path.name} {clip.video}/{clip.audio} {clip.size} EOF={end is not None} "
          f"{times[-1]:.2f}/{duration:.2f}s frames={presented} changes={changes} "
          f"997Hz={audio['power_997hz']:.1%} RMS={audio['rms_dbfs']:.1f}dBFS", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true", help="require playback through end of each clip")
    parser.add_argument("cases", nargs="*", help=", ".join(CASES))
    args = parser.parse_args()
    names = args.cases or list(CASES)
    for name in names:
        if name not in CASES:
            parser.error(f"unknown case {name}")
    use_test_display()
    failed = 0
    for name in names:
        try:
            with tempfile.TemporaryDirectory(prefix="auto-video-linux-") as tmp:
                verify(name, CASES[name], Path(tmp), args.full)
        except Exception as error:
            failed += 1
            # Keep the teardown log even for verbose per-frame diagnostics.
            detail = str(error)
            if len(detail) > 1800:
                detail = detail[:900] + "\n...\n" + detail[-900:]
            print(f"FAIL {name} {detail}", file=sys.stderr, flush=True)
    print(f"{len(names) - failed}/{len(names)} passed")
    return int(failed > 0)


if __name__ == "__main__":
    sys.exit(main())
