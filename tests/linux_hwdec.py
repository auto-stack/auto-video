"""Check the actual libmpv decoder, moving video and audio for four Linux codecs.

python3 tests/linux_hwdec.py --expect nvdec-copy
python3 tests/linux_hwdec.py --hwdec no hevc av1
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
from pathlib import Path
import sys
import tempfile

from ace_acceptance import run_ace_window, states_map
from linux_audio import capture_audio
from linux_display import use_test_display
from linux_playback import CASES, make_clip, sample_screen


CODECS = ("h264", "hevc", "vp9", "av1")
DECODERS = ("nvdec-copy", "vaapi-copy", "vdpau-copy", "no")


def check(name, args, root):
    clip = CASES["4k" if name == "h264" else name]
    if not args.quick:
        clip = replace(clip, size="3840x2160")
    path = root / f"{name}.{clip.ext}"
    make_clip(path, clip)
    empty = root / "empty"
    empty.mkdir()
    with capture_audio() as capture, ThreadPoolExecutor(max_workers=1) as pool:
        env = {**capture.env, "AUTO_OPEN_PATH": str(path), "AUTO_VIDEO_METRICS": "1",
               "AUTO_VIDEO_RENDERER": "texture", "AUTO_VIDEO_HWDEC": args.hwdec}
        # The final action also ends the scripted window. Leave time for
        # driver initialization and the five-second clip under concurrent load.
        future = pool.submit(run_ace_window, media_root=empty, extra_env=env,
                             script="400:clickmsg:0:VolUp", hold_ms=24000)
        changes = sample_screen(future)
        proc, evidence = future.result()
    state = states_map(evidence)
    if state["st_current_file"] != path.name or state["st_media_error"]:
        raise AssertionError(f"failed to load {path.name}: {state['st_media_error']}")
    prefix = "[auto-video] "
    samples = [json.loads(line[len(prefix):]) for line in proc.stderr.splitlines()
               if line.startswith(prefix + "{")]
    active = [s for s in samples if (s["time"] or 0) >= 0.25 and s["submitted"] >= 3]
    if not active or max(s["time"] for s in active) < 3.8:
        raise AssertionError(f"no sustained playback, last samples {samples[-2:]}")
    actual = {s["hwdec"] for s in active}
    formats = {s["video_format"] for s in active}
    errors = max(s["render_errors"] for s in samples)
    submitted = max(s["submitted"] for s in active)
    print(f"{name} {clip.size} requested={args.hwdec} hwdec={actual} pixel_format={formats} "
          f"{submitted=} render_errors={errors} {changes=}", flush=True)
    if errors or changes < 2 or not all(actual) or not all(formats):
        raise AssertionError("render failure, static image or missing decoder metadata")
    capture.assert_tone()
    if args.expect and actual != {args.expect}:
        raise AssertionError(f"expected {args.expect}, observed {actual}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hwdec", default="auto-copy", choices=("auto-copy", *DECODERS))
    parser.add_argument("--expect", choices=DECODERS, help="fail on fallback or decoder change")
    parser.add_argument("--quick", action="store_true", help="keep HEVC, VP9 and AV1 at 640x360")
    parser.add_argument("codecs", nargs="*", help=", ".join(CODECS))
    args = parser.parse_args()
    names = args.codecs or CODECS
    if not set(names).issubset(CODECS):
        parser.error("supported codecs are " + ", ".join(CODECS))
    if args.hwdec == "no":
        if args.expect not in (None, "no"):
            parser.error("--hwdec no requires software decoding")
        args.expect = "no"
    use_test_display()
    failed = 0
    for name in names:
        try:
            with tempfile.TemporaryDirectory(prefix="auto-video-hwdec-") as tmp:
                check(name, args, Path(tmp))
        except Exception as error:
            failed += 1
            print(f"FAIL {name} {str(error)[:1800]}", file=sys.stderr, flush=True)
    print(f"{len(names) - failed}/{len(names)} passed")
    return int(failed > 0)


if __name__ == "__main__":
    sys.exit(main())
