"""Run comparable Linux/X11 playback tests, saving samples and summary as JSON.

Runs the actual app, mpv and VLC sequentially. The default target is 1280x720
for UHD sources. Use --uhd on a desktop large enough for 3840x2160 video.
Use --markers only for clips from make_sync_clip.py or prepare_hdr_benchmark.sh.
"""
import argparse
from contextlib import ExitStack, suppress
import ctypes as ct
import json
import math
import os
from pathlib import Path
import re
import signal
import shutil
import threading
import statistics
import subprocess
import sys
import time

import psutil
from Xlib import display

from sync_probe import SyncProbe, close_player, monitor_sink, p95, screen_on

ROOT = Path(__file__).resolve().parents[1]


class Gpu:
    """NVML readings are device wide. Never substitute 0 for an unsupported metric."""
    def __init__(self):
        self.lib = ct.CDLL("libnvidia-ml.so.1")
        self.dev = ct.c_void_p()
        if self.lib.nvmlInit_v2() or self.lib.nvmlDeviceGetHandleByIndex_v2(0, ct.byref(self.dev)):
            raise OSError("NVML unavailable")

    def sample(self):
        rates = (ct.c_uint * 2)()
        decoder, period = ct.c_uint(), ct.c_uint()
        general = self.lib.nvmlDeviceGetUtilizationRates(self.dev, ct.byref(rates))
        decode = self.lib.nvmlDeviceGetDecoderUtilization(self.dev, ct.byref(decoder), ct.byref(period))
        return {"gpu": None if general else rates[0], "decoder": None if decode else decoder.value}


class EngineMonitor:
    """Sample the NVIDIA process, keeping unrelated PIDs out of the report."""
    def __init__(self, pid):
        self.proc = None
        self.pid = str(pid)
        self.current = {}
        if shutil.which("nvidia-smi"):
            self.proc = subprocess.Popen(["nvidia-smi", "pmon", "-s", "u", "-d", "1"],
                                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            self.worker = threading.Thread(target=self.read, daemon=True)
            self.worker.start()

    def read(self):
        for line in self.proc.stdout:
            fields = line.split()
            if len(fields) < 7 or fields[1] != self.pid:
                continue
            self.current = {"player_sm": numeric(fields[3]), "player_decoder": numeric(fields[6])}

    def close(self):
        if self.proc:
            self.proc.terminate()
            self.proc.wait(timeout=4)
            self.worker.join(1)


def command(name, args):
    if name in ("auto", "texture", "software"):
        renderer = "gpu-next" if name == "auto" else "texture"
        decode = "vulkan" if name == "auto" and args.direct else "auto-copy"
        return [sys.executable, str(ROOT / "play.py"), "--metrics", "--renderer", renderer,
                "--hdr", "auto", "--hwdec", "no" if name == "software" else decode, str(args.file)]
    if name == "vlc":
        return [args.vlc, "--ignore-config", "--no-video-title-show", "--no-metadata-network-access",
                *(["--no-disable-screensaver"] if args.screen_off else []),
                "--stats", "-I", "oldrc", "--rc-fake-tty", "--no-repeat", "--no-loop",
                "--avcodec-hw=any", "--vout=gl", "--aout=pulse", "--zoom=1" if args.uhd else "--zoom=0.33333333",
                "--no-quiet-synchro", "-vvv", str(args.file)]
    backend = (["--hwdec=vulkan", "--gpu-api=vulkan", "--gpu-context=x11vk",
                "--vulkan-async-compute=no", "--vulkan-async-transfer=no"]
               if args.direct else ["--hwdec=auto-copy", "--gpu-api=opengl"])
    return [args.mpv, "--no-config", "--vo=gpu-next", *backend,
            *(["--stop-screensaver=no", "--vulkan-swap-mode=immediate"] if args.screen_off else []),
            "--ao=pulse", "--geometry=3840x2160" if args.uhd else "--geometry=1280x720", "--no-osc", "--no-input-default-bindings",
            "--target-prim=bt.709", "--target-trc=srgb", "--video-sync=audio", "--framedrop=vo",
            "--term-status-msg=MPV ${=time-pos} ${=avsync} ${hwdec-current} ${frame-drop-count} "
            "${decoder-frame-drop-count} ${vo-delayed-frame-count} ${video-params/pixelformat:unknown} "
            "${video-out-params/pixelformat:unknown} ${video-out-params/hw-pixelformat:unknown} "
            "${current-vo:unknown}", str(args.file)]


def numeric(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except ValueError:
        return None


def parse(name, data):
    if name == "vlc":
        counters = {}
        for key, field in (("frames displayed", "displayed"), ("frames lost", "dropped"),
                           ("buffers lost", "audio_lost"), ("buffers played", "audio_played")):
            entries = re.findall(r"\| " + key + r"\s*:\s*(\d+)", data)
            if entries:
                counters[field] = int(entries[-1])
        clock = re.findall(r"(?:^|\n)(\d+)\r?\n", data)
        if not clock or not counters:
            return None
        decoders = re.findall(r'using hw decoder module "([^"]+)"', data)
        return dict(counters, time=int(clock[-1]), hwdec=decoders[-1] if decoders else None)
    if name == "mpv":
        for line in reversed(data.splitlines()):
            fields = line.strip().split()
            if len(fields) in (7, 11) and fields[0] == "MPV" and numeric(fields[1]) is not None:
                row = dict(time=numeric(fields[1]), avsync=numeric(fields[2]), hwdec=fields[3],
                           dropped=numeric(fields[4]), decoder_dropped=numeric(fields[5]),
                           vo_delayed=numeric(fields[6]))
                if len(fields) == 11:
                    row.update(video_format=fields[7], out_format=fields[8],
                               hw_format=fields[9], renderer=fields[10])
                return row
    else:
        for line in reversed(data.splitlines()):
            if line.startswith("[auto-video] {"):
                try:
                    return json.loads(line.split(" ", 1)[1])
                except ValueError:
                    continue


def summary(rows, warmup):
    frames = [row for row in rows if row.get("time") is not None and row["time"] >= warmup]
    if len(frames) < 4:
        return {"error": "insufficient samples with a playback clock"}

    def values(key):
        return [row[key] for row in frames if row.get(key) is not None]

    def delta(key):
        seq = values(key)
        return seq[-1] - seq[0] if len(seq) > 1 else None

    result = {"samples": len(frames), "elapsed": round(delta("wall"), 2),
              "start": frames[0]["time"], "end": frames[-1]["time"],
              "hwdec": sorted(set(values("hwdec")))}
    if drops := values("dropped"):
        result.update(startup_dropped=drops[0], total_dropped=drops[-1])
    for metric in ["cpu", "gpu", "decoder", "player_sm", "player_decoder"]:
        series = values(metric)
        if series:
            result[metric] = {"mean": round(statistics.mean(series), 2), "p95": p95(series), "n": len(series)}
    for metric in ["displayed", "submitted", "dropped", "decoder_dropped", "vo_delayed",
                   "audio_lost", "audio_played", "upload_dropped", "render_errors"]:
        if (change := delta(metric)) is not None:
            result[metric] = change
    av = [1000 * abs(v) for v in values("avsync")]
    if av:
        result["clock_abs_ms_p95"] = p95(av)
    for key in ["surface", "renderer", "mapping", "video_format", "audio", "gamma", "primaries",
                "gpu_api", "out_format", "hw_format", "interop", "hdr_requested", "target_hint", "target_transfer",
                "swap_mode", "screen_off_test"]:
        if series := values(key):
            result[key] = series[-1]
    if values("controls_idle"):
        result["idle_samples"] = sum(values("controls_idle"))
    if values("out_format"):
        result["direct_samples"] = sum(
            row.get("hwdec") == row.get("video_format") == row.get("out_format") == "vulkan"
            and row.get("renderer") == "gpu-next" for row in frames)
    return result


def continuity_error(rows, warmup, uhd, sync=None):
    """Reject seeks and a desktop smaller than the requested UHD run."""
    previous = None
    last_progress = None
    for row in rows:
        if row.get("screen_off_test") and row.get("screen_on") is not False:
            return "screen-off test requires confirmed sleeping display"
        if uhd and not row.get("screen_off_test") and row.get("screen_on") is False:
            return "X11 display powered down during UHD benchmark"
        position = row.get("time")
        # Parsers may retain the last complete log message across samples.
        # A stale status line must never count as sustained playback.
        if position is not None and position >= warmup and (
                last_progress is None or position > last_progress["time"]):
            last_progress = row
        elif last_progress and row["wall"] - last_progress["wall"] > 4:
            return f"playback clock stalled at {last_progress['time']:.2f}"
        if position is None:
            continue
        if previous is not None:
            jump = row["time"] - previous["time"]
            wall = row["wall"] - previous["wall"]
            if jump < -1 or jump > wall + 4:
                return f"discontinuous clock at {previous['time']:.2f} -> {row['time']:.2f}"
        previous = row
        if uhd and row["time"] >= warmup and row.get("surface"):
            w, h = row["surface"]
            if w < 3840 or h < 2160:
                return f"UHD surface reduced to {w}x{h}"
        if uhd and row["time"] >= warmup and row.get("window_size"):
            w, h = row["window_size"]
            if w < 3840 or h < 2160:
                return f"UHD window reduced to {w}x{h}"
    if uhd and sync and (win := sync.get("window")):
        w, h = win.get("child", [win["width"], win["height"]])[:2]
        if w < 3840 or h < 2160:
            return f"UHD window reduced to {w}x{h}"
    return None


def save_report(path, name, rows, sync, warmup, target, uhd, direct=False, shutdown=None):
    stats = summary(rows, warmup)
    if problem := continuity_error(rows, warmup, uhd, sync):
        stats["error"] = problem
    if name == "auto" and stats.get("renderer") not in ("gpu-next", "gpu"):
        stats.setdefault("error", "native GPU renderer not confirmed, check for texture fallback")
    if direct and name in ("auto", "mpv") and stats.get("direct_samples", 0) != stats.get("samples"):
        stats.setdefault("error", "Vulkan Video direct path not confirmed throughout measurement")
    stats["reached_target"] = (stats.get("end") or 0) >= target - 1
    # At the 2 s cadence of both marker generators, a few successful pairs
    # cannot establish that a long run actually produced visible playback.
    coverage = None if sync is None else len(sync["pairs"]) + 1 >= max(4, int(target * 0.45))
    if coverage is False:
        stats.setdefault("error", "insufficient marker coverage")
    if uhd and sync is not None and not sync.get("window"):
        stats.setdefault("error", "UHD window dimensions not confirmed")
    if shutdown is not None and (not shutdown["wm_delete"] or shutdown["status"] != 0):
        stats.setdefault("error", "normal window shutdown not confirmed")
    passed = stats["reached_target"] and "error" not in stats
    report = {"name": name, "warmup": warmup, "target": target,
              "direct_requested": direct and name in ("auto", "mpv"),
              "marker_coverage_ok": coverage, "passed": passed,
              "summary": stats, "sync": sync, "samples": rows}
    if shutdown is not None:
        report["shutdown"] = shutdown
    path.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(name, stats, flush=True)
    if sync:
        print(name, "markers", len(sync["pairs"]), sync["median_audio_minus_video_ms"],
              sync["p95_abs_ms"], sync["window"], flush=True)
    return passed


def run(name, args, gpu):
    folder = args.output
    log_file = folder / (name + ".log")
    rows = []
    checkpoints = sorted(set(args.checkpoint))
    layout = "normal" if name in ("mpv", "vlc") else "auto-video"
    probe = SyncProbe(layout, fullscreen=args.fullscreen) if args.markers else None
    shutdown = None
    with ((probe or monitor_sink()) as target, log_file.open("wb") as log,
          log_file.open("rb") as reader, ExitStack() as cleanup):
        if probe and args.uhd:
            # The pixel sampler owns its Xlib connection while running.
            # Interleaving DPMS queries on it can strand a pending reply.
            power = display.Display()
            cleanup.callback(power.close)
        env = dict(os.environ, LC_ALL="C", AUTO_VM_WINDOW="1601x882", WINIT_X11_SCALE_FACTOR="1")
        env.update(probe.env if probe else {"PULSE_SINK": target})
        env.pop("AUTO_VIDEO_SCREEN_OFF", None)
        if args.screen_off:
            # This never changes DPMS or session lock settings. Match the two
            # Vulkan swapchains, and disable vblank waits in VLC's GL output.
            env.update(AUTO_VIDEO_SCREEN_OFF="1", __GL_SYNC_TO_VBLANK="0", ICED_PRESENT_MODE="no_vsync")
        # All players use the same kind of private Pulse sink.
        env["PIPEWIRE_REMOTE"] = "auto-video-use-pulse"
        env.pop("AUTO_UI_SCRIPT", None)
        env.pop("AUTO_UI_EVIDENCE_PATH", None)
        if args.uhd:
            env.update(AUTO_VM_WINDOW="3840x2322", AUTO_UI_SCRIPT="3:clickmsg:0:TogglePlaylist")
        proc = subprocess.Popen(command(name, args), env=env, start_new_session=True,
                                stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT)
        try:
            monitor = EngineMonitor(proc.pid)
            cleanup.callback(monitor.close)
            player = psutil.Process(proc.pid)
            player.cpu_percent()
            start = time.monotonic()
            if probe:
                probe.start(proc)
            data = ""
            hwdec = None
            while proc.poll() is None:
                if name == "vlc":
                    try:
                        proc.stdin.write(b"stats\nget_time\n")
                        proc.stdin.flush()
                    except BrokenPipeError:
                        break
                time.sleep(1)
                if proc.poll() is not None:
                    break
                data = (data + reader.read().decode(errors="replace"))[-65536:]
                state = parse(name, data)
                elapsed = time.monotonic() - start
                if name == "vlc" and state and state.get("hwdec"):
                    hwdec = state["hwdec"]
                row = dict(wall=round(elapsed, 3), cpu=player.cpu_percent(), **(gpu.sample() if gpu else {}))
                if probe and args.uhd:
                    row["screen_on"] = screen_on(power)
                    row["screen_off_test"] = args.screen_off
                row.update(monitor.current)
                monitor.current = {}
                if state:
                    row.update(state)
                    if name == "vlc":
                        row["hwdec"] = hwdec
                if probe and probe.probe.last:
                    win = probe.probe.last
                    row["window_size"] = win.get("child", [win["width"], win["height"]])[:2]
                rows.append(row)
                if probe and probe.video and time.monotonic() - probe.video[-1][2] > 5:
                    raise RuntimeError("X11 video marker probe stopped receiving pixels")
                if len(rows) % 20 == 1:
                    print(name, row, flush=True)
                if continuity_error(rows[-6:], args.warmup, args.uhd):
                    break
                if elapsed > 30 and not any(r.get("time") is not None for r in rows):
                    break
                while checkpoints and (row.get("time") or 0) >= checkpoints[0]:
                    checkpoint = checkpoints.pop(0)
                    save_report(folder / f"{name}-{checkpoint}.json", name, rows,
                                probe.snapshot() if probe else None, args.warmup, checkpoint, args.uhd, args.direct)
                if (row.get("time") or 0) >= args.seconds or elapsed > args.seconds + 18:
                    break
            sync = probe.result() if probe else None
            if args.check_close and name in ("auto", "texture", "software"):
                sent = proc.poll() is None and close_player(probe.conn, proc.pid)
                if sent:
                    with suppress(subprocess.TimeoutExpired):
                        proc.wait(timeout=7)
                # Keep the result from before forced cleanup, including a hang.
                shutdown = dict(wm_delete=sent, status=proc.poll())
        finally:
            if proc.poll() is None:
                if name == "vlc":
                    try:
                        proc.stdin.write(b"quit\n")
                        proc.stdin.flush()
                    except BrokenPipeError:
                        proc.terminate()
                else:
                    proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
            with suppress(BrokenPipeError):
                proc.stdin.close()
    return save_report(folder / (name + ".json"), name, rows, sync, args.warmup, args.seconds,
                       args.uhd, args.direct, shutdown)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--players", nargs="+", choices=["auto", "texture", "software", "mpv", "vlc"],
                        default=["auto", "mpv", "vlc"])
    parser.add_argument("--mpv", default="mpv")
    parser.add_argument("--vlc", default="vlc")
    parser.add_argument("--seconds", type=int, default=180)
    parser.add_argument("--checkpoint", type=int, action="append", default=[],
                        help="save a shorter prefix during a long run, may be repeated")
    parser.add_argument("--warmup", type=int, default=5)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--markers", action="store_true")
    parser.add_argument("--check-close", action="store_true",
                        help="require Auto Video to exit normally after WM_DELETE_WINDOW")
    parser.add_argument("--screen-off", action="store_true",
                        help="separate X11 benchmark while DPMS is off, using immediate presentation")
    parser.add_argument("--direct", action="store_true",
                        help="require Vulkan Video decode and GPU frames in both Auto Video and mpv")
    parser.add_argument("--fullscreen", action="store_true", help="request fullscreen on the probed X11 window")
    parser.add_argument("--uhd", action="store_true", help="request a 3840x2160 physical viewport on a sufficiently large desktop")
    args = parser.parse_args()
    if args.screen_off and not (args.direct and args.uhd and args.markers
                                and set(args.players) <= {"auto", "mpv", "vlc"}):
        parser.error("--screen-off requires --direct --uhd --markers and native players")
    if args.fullscreen and not args.markers:
        parser.error("--fullscreen requires the X11 window probe (--markers)")
    if args.check_close and not args.markers:
        parser.error("--check-close requires the X11 window probe (--markers)")
    if args.warmup < 0 or args.seconds < args.warmup + 4:
        parser.error("allow at least four seconds of measurement after warm-up")
    if any(not args.warmup + 4 <= t < args.seconds for t in args.checkpoint):
        parser.error("checkpoint must lie between warm-up + 4 s and the end")
    args.file = args.file.resolve(strict=True)
    args.output.mkdir(parents=True, exist_ok=True)
    try:
        gpu = Gpu()
    except OSError:
        gpu = None
    baseline = []
    if gpu:
        for _ in range(6):
            baseline.append(gpu.sample())
            time.sleep(1)
    (args.output / "baseline.json").write_text(json.dumps(baseline))
    passed = []
    for player in args.players:
        passed.append(run(player, args, gpu))
        time.sleep(2)
    return 0 if all(passed) else 1


if __name__ == "__main__":
    def interrupt(*_):
        # Unwind the probe, Pulse module and player when a runner cancels a job.
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupt)
    sys.exit(main())
