"""Repeated X11 start / normal WM close for the marked 4K clip."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from linux_benchmark import ROOT, parse
from sync_probe import SyncProbe, child, close_player, screen_on


def run(args, index):
    log = args.output / f"startup-{index}.log"
    cmd = [sys.executable, ROOT / "play.py", "--metrics", "--hwdec", "vulkan", args.file]
    states = []
    with SyncProbe("auto-video", fullscreen=True) as probe, \
            log.open("w") as sink, log.open() as reader:
        env = dict(os.environ, **probe.env, WINIT_X11_SCALE_FACTOR="1", AUTO_VM_WINDOW="3840x2322",
                   AUTO_UI_SCRIPT="3:clickmsg:0:TogglePlaylist", PIPEWIRE_REMOTE="auto-video-use-pulse")
        for key in ("AUTO_UI_EVIDENCE_PATH", "AUTO_UI_HOLD_MS", "AUTO_UI_TICK_INTERVAL_MS"):
            env.pop(key, None)
        display_start = screen_on(probe.conn)
        start = time.monotonic()
        first = None
        with child(cmd, env=env, stdout=sink, stderr=sink) as proc:
            probe.start(proc)
            while proc.poll() is None and time.monotonic() - start < args.timeout:
                for line in reader:
                    if not line.startswith("[auto-video] {"):
                        continue
                    state = parse("auto", line)
                    if state and state.get("time") is not None:
                        if first is None:
                            first = round(time.monotonic() - start, 3)
                        states.append(state)
                if states and states[-1]["time"] >= 3.6:
                    break
                time.sleep(0.05)
            sync = probe.result()
            display_end = screen_on(probe.conn)
            closed = proc.poll() is None and close_player(probe.conn, proc.pid)
            if closed:
                try:
                    proc.wait(timeout=7)
                except subprocess.TimeoutExpired:
                    pass
            status = proc.poll()
    last = states[-1] if states else {}
    pairs = len(sync["pairs"]) + int(sync["first_pair_excluded"] is not None)
    video = [s for s in states if s["time"] > 0.1]
    direct = bool(video) and all(s.get("vulkan_direct") and s.get("interop") == "vulkan" for s in video)
    reached = last.get("time", 0) >= 3.6 and pairs >= 2
    diagnostics = log.read_text(errors="replace")
    api = last.get("gpu_api")
    vo_retries = diagnostics.count("[auto-video] VO init failed, retry=")
    surface_retries = diagnostics.count("[auto-video] wgpu-surface attempt=")
    if args.expect == "surface-abort":
        passed = (status == 78 and surface_retries == 3 and
                  "[auto-video] wgpu-surface-failed" in diagnostics and not video)
    else:
        expected = direct if args.expect == "direct" else (
            api == "opengl" and vo_retries == 2 and last.get("renderer") in ("gpu", "gpu-next"))
        passed = reached and expected and closed and status == 0
    return dict(attempt=index, first_status_s=first, media_s=last.get("time"), matched=pairs,
                display_on=[display_start, display_end], dropped=last.get("dropped"),
                expected=args.expect, api=api, decoder=last.get("hwdec"),
                surface_retries=surface_retries, vo_retries=vo_retries,
                texture_fallback="X11 unavailable, using embedded texture" in diagnostics,
                direct=direct, wm_delete=closed, status=status, passed=passed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cycles", type=int, default=10)
    parser.add_argument("--timeout", type=float, default=22)
    parser.add_argument("--expect", choices=("direct", "opengl", "surface-abort"), default="direct",
                        help="use alternate expectations only with the isolated fault-test build")
    args = parser.parse_args()
    args.file = args.file.resolve(strict=True)
    if args.cycles < 1 or args.timeout < 5:
        parser.error("provide positive cycles and at least 5 seconds")
    args.output.mkdir(parents=True, exist_ok=True)
    records = []
    for index in range(1, args.cycles + 1):
        result = run(args, index)
        print(result, flush=True)
        records.append(result)
        (args.output / "startup.json").write_text(json.dumps(records, indent=2) + "\n")
    return 0 if all(item["passed"] for item in records) else 1


if __name__ == "__main__":
    def interrupt(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupt)
    sys.exit(main())
