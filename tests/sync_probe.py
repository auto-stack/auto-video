"""Compare flash/beep onsets from tests/make_sync_clip.py on a local X11 desktop.

python3 tests/sync_probe.py --seconds 21 --output tmp/sync.json -- mpv --ao=pulse clip.mp4

Requires python-xlib, pactl and parec. Positive audio_minus_video_ms means audio
arrived later. This probes pixels and a private audio monitor, not a physical
display or loudspeakers. Never samples the X root or the default audio source.
"""
import argparse
from array import array
from contextlib import ExitStack, contextmanager
import json
import math
import os
from pathlib import Path
import signal
import statistics
import subprocess
import sys
import threading
import time
import uuid

from Xlib import X, Xatom, display, error, protocol
from Xlib.ext import dpms, res


def client_windows(conn, atom):
    root = conn.screen().root
    clients = root.get_full_property(atom, Xatom.WINDOW)
    if clients and len(clients.value):
        for wid in clients.value:
            yield conn.create_resource_object("window", wid)
        return
    # Weston may reparent Xwayland clients into decoration windows without
    # publishing an EWMH client list. Callers must still verify ownership.
    for outer in root.query_tree().children:
        yield outer
        try:
            yield from outer.query_tree().children
        except error.XError:
            continue


def close_player(conn, pid):
    """Send WM_DELETE_WINDOW only to our own managed top level."""
    for window in client_windows(conn, conn.intern_atom("_NET_CLIENT_LIST")):
        try:
            owner = window.get_full_property(conn.intern_atom("_NET_WM_PID"), Xatom.CARDINAL)
            if owner is None or not len(owner.value) or owner.value[0] != pid:
                continue
            delete = conn.intern_atom("WM_DELETE_WINDOW")
            if delete not in (window.get_wm_protocols() or []):
                continue
            window.send_event(protocol.event.ClientMessage(window=window,
                client_type=conn.intern_atom("WM_PROTOCOLS"), data=(32, [delete, X.CurrentTime, 0, 0, 0])))
            conn.flush()
            return True
        except error.XError:
            continue
    return False


def screen_on(conn):
    """Read display power only. Virtual X servers may lack DPMS."""
    if conn.has_extension(dpms.extname):
        try:
            return conn.dpms_info().power_level == dpms.DPMSModeOn
        except (AttributeError, error.XError):
            pass
    return None


def pactl(*args):
    return subprocess.check_output(["pactl", *args], text=True, timeout=6).strip()


@contextmanager
def monitor_sink():
    name = "auto_video_sync_" + uuid.uuid4().hex
    default = pactl("get-default-sink")
    module = pactl("load-module", "module-null-sink", f"sink_name={name}",
                   "rate=48000", "channels=2", "sink_properties=device.description=AutoVideoSync")
    try:
        if pactl("get-default-sink") != default:
            raise RuntimeError("temporary sink became the default; refusing to record")
        if not any(row.split()[1] == name + ".monitor" for row in pactl("list", "short", "sources").splitlines()):
            raise RuntimeError("temporary sink has no monitor")
        yield name
    finally:
        pactl("unload-module", module)


@contextmanager
def child(command, **kwargs):
    proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, start_new_session=True, **kwargs)
    try:
        yield proc
    finally:
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()


class WindowProbe:
    """Select a mapped client belonging to the process group we just launched."""
    def __init__(self, conn, pgid, auto_video, fullscreen=False):
        self.conn = conn
        self.pgid = pgid
        self.auto_video = auto_video
        self.request_fullscreen = fullscreen
        self.pid_atom = conn.intern_atom("_NET_WM_PID")
        self.clients_atom = conn.intern_atom("_NET_CLIENT_LIST_STACKING")
        self.last = None

    def belongs(self, window):
        pid = window.get_full_property(self.pid_atom, Xatom.CARDINAL)
        if pid and len(pid.value):
            owner = int(pid.value[0])
        elif self.conn.has_extension("X-Resource"):
            # VLC's XCB window may only have the X server's local PID.
            try:
                ids = self.conn.res_query_client_ids(
                    [{"client": window.id, "mask": res.LocalClientPIDMask}]).ids
            except (error.XError, AttributeError):
                return False
            if not ids or not ids[0].value:
                return False
            owner = ids[0].value[0]
        else:
            return False
        try:
            return owner > 0 and os.getpgid(owner) == self.pgid
        except ProcessLookupError:
            return False

    def select(self):
        root = self.conn.screen().root
        candidates = []
        for win in client_windows(self.conn, self.clients_atom):
            try:
                if not self.belongs(win) or win.get_attributes().map_state != X.IsViewable:
                    continue
                size = win.get_geometry()
                if size.width >= 240 and size.height >= 160:
                    candidates.append((size.width * size.height, win, size))
            except error.XError:
                continue
        if not candidates:
            return None
        _, win, size = max(candidates, key=lambda row: row[0])
        if self.request_fullscreen:
            # One request for the test's own mapped window. Do not change
            # display modes or undo subsequent user window management.
            self.request_fullscreen = False
            fullscreen = self.conn.intern_atom("_NET_WM_STATE_FULLSCREEN")
            event = protocol.event.ClientMessage(
                window=win, client_type=self.conn.intern_atom("_NET_WM_STATE"),
                data=(32, [1, fullscreen, 0, 1, 0]))
            root.send_event(event, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
            self.conn.flush()
        # Restrict capture to a viewable window owned by this process group.
        # The default ACE layout leaves 321 px on the right and 162 px for
        # the header and footer. Embedded output gives its exact size below.
        if self.auto_video:
            scale = max(1, round(size.width / 1601))
            if size.width >= 3800:
                scale = 1
            x = size.width // 2 if size.width >= 3800 else round((size.width - 321 * scale) / 2)
            y = 48 * scale + round((size.height - 162 * scale) / 2)
        else:
            x, y = size.width // 2, size.height // 2
        self.last = {"width": size.width, "height": size.height, "pixel": [x, y]}
        # GL and native embedded outputs can use a separate X drawable.
        # Never follow an arbitrary foreign child overlapping our probe.
        for _ in range(4):
            for sub in reversed(win.query_tree().children):
                if not self.belongs(sub) or sub.get_attributes().map_state != X.IsViewable:
                    continue
                geom = sub.get_geometry()
                if (geom.width >= 240 and geom.height >= 160
                        and geom.x <= x < geom.x + geom.width and geom.y <= y < geom.y + geom.height):
                    x -= geom.x
                    y -= geom.y
                    win = sub
                    if self.auto_video and abs(geom.width / geom.height - 16 / 9) < 0.1:
                        x, y = geom.width // 2, geom.height // 2
                    self.last["child"] = [geom.width, geom.height, x, y]
                    break
            else:
                break
        return win, x, y

    @staticmethod
    def brightness(target):
        win, x, y = target
        img = win.get_image(x, y, 1, 1, X.ZPixmap, 0xffffffff)
        if img is None or img.depth not in (24, 30, 32):
            raise RuntimeError("expected a 24-, 30- or 32-bit X11 window")
        if img.depth == 30:
            value = int.from_bytes(img.data[:4], sys.byteorder)
            return ((value >> 12) & 255)
        return sum(img.data[:3]) // 3


def is_tone(samples):
    # Goertzel energy around 997 Hz. Require audible level and a dominant tone.
    if not any(samples):
        return False
    coef = 2 * math.cos(2 * math.pi * 997 / 48000)
    a = b = energy = 0
    for value in samples:
        a, b = value + coef * a - b, a
        energy += value * value
    return energy > len(samples) * 60 ** 2 and 2 * (a * a + b * b - coef * a * b) > 0.6 * len(samples) * energy


def capture_audio(stream, samples):
    # Work in 5 ms windows, timestamped relative to each pipe read. No raw PCM
    # leaves memory. Server and driver latency before the pipe remains unknown.
    pending = bytearray()
    while block := os.read(stream.fileno(), 16384):
        received = time.monotonic()
        pending.extend(block)
        while len(pending) >= 480:
            stamp = received - (len(pending) - 240) / 96000
            samples.append((stamp, is_tone(array("h", pending[:480])), received))
            del pending[:480]


def capture_video(probe, samples, stop):
    target, refresh = None, 0
    while not stop.is_set():
        now = time.monotonic()
        if now >= refresh:
            try:
                target = probe.select()
            except error.XError:
                target = None
            refresh = now + (0.5 if target else 0.08)
        if target:
            try:
                before = time.monotonic()
                level = probe.brightness(target)
                after = time.monotonic()
                samples.append(((before + after) / 2, level, after))
            except error.XError:
                target, refresh = None, 0
        stop.wait(0.005)


def onsets(samples):
    """Require preceding darkness/silence and a complete ~160 ms marker."""
    start = last_off = None
    edges = []
    for stamp, active, _ in samples:
        if active and start is None and last_off is not None:
            start = (last_off + stamp) / 2
        if not active:
            if start is not None and 0.055 <= stamp - start <= 0.35:
                edges.append(start)
            start = None
            last_off = stamp
    return edges


def p95(values):
    return round(sorted(values)[math.ceil(0.95 * len(values)) - 1], 2) if values else None


def report(audio, video, origin):
    flashes = onsets((stamp, level >= 80, received) for stamp, level, received in video)
    beeps = onsets(audio)
    pairs = []
    used = set()
    for flash in flashes:
        candidates = [t for t in beeps if t not in used and abs(t - flash) <= 0.6]
        if candidates:
            beep = min(candidates, key=lambda t: abs(t - flash))
            used.add(beep)
            pairs.append({"flash_s": round(flash-origin, 4), "beep_s": round(beep-origin, 4),
                          "audio_minus_video_ms": round(1000 * (beep-flash), 2)})
    # Discard both startup transients and any unmatched marks, never fill gaps.
    deltas = [pair["audio_minus_video_ms"] for pair in pairs[1:]]

    def gap(rows, index):
        return p95([1000 * (b[index] - a[index]) for a, b in zip(rows, rows[1:]) if b[index] > a[index]])

    video_gap = gap(video, 0)
    audio_gap = gap(audio, 2)
    # This is an approximate sampling budget, not a calibrated confidence
    # interval. A mixer or display can introduce a further systematic shift.
    margin = round(video_gap / 2 + audio_gap + 2.5, 2) if video_gap and audio_gap else None
    median = statistics.median(deltas) if deltas else None
    return {
        "flash_count": len(flashes), "beep_count": len(beeps),
        "unmatched_flashes": len(flashes) - len(pairs),
        "unmatched_beeps": len(beeps) - len(pairs),
        "first_pair_excluded": pairs[0] if pairs else None, "pairs": pairs[1:],
        "median_audio_minus_video_ms": round(median, 2) if deltas else None,
        "median_absolute_deviation_ms": round(statistics.median(abs(d - median) for d in deltas), 2) if deltas else None,
        "p95_abs_ms": p95([abs(x) for x in deltas]),
        "video_sample_gap_p95_ms": video_gap,
        "audio_pipe_gap_p95_ms": audio_gap,
        "estimated_sampling_margin_ms": margin,
        "audio_window_ms": 5,
        "min_luma": min((v[1] for v in video), default=None),
        "max_luma": max((v[1] for v in video), default=None),
        "scope": "Audio monitor minus X11 image; positive means audio later. Monitor, compositor and device latency uncalibrated.",
    }


class SyncProbe:
    """Capture markers in parallel with a benchmark, leaving process control to the caller.

    with SyncProbe(layout="normal") as probe:
        proc = subprocess.Popen(cmd, env={**os.environ, **probe.env}, start_new_session=True)
        probe.start(proc)
        proc.wait()
        measurement = probe.result()
    """

    def __init__(self, layout="normal", fullscreen=False):
        self.layout = layout
        self.fullscreen = fullscreen
        self.audio, self.video = [], []
        self.errors = []
        self.stop = threading.Event()
        self.workers = []
        self.stack = ExitStack()

    def __enter__(self):
        try:
            self.conn = display.Display()
            self.stack.callback(self.conn.close)
            name = self.stack.enter_context(monitor_sink())
            self.env = {"PULSE_SINK": name}
            record = ["parec", "--raw", "--device=" + name + ".monitor", "--rate=48000",
                      "--format=s16ne", "--channels=1", "--latency-msec=5", "--process-time-msec=2"]
            self.monitor = self.stack.enter_context(child(record, stdout=subprocess.PIPE))
            self._launch(capture_audio, self.monitor.stdout, self.audio)
            return self
        except BaseException:
            self.stack.close()
            raise

    def _launch(self, function, *args):
        def threaded():
            try:
                function(*args)
            except Exception as exc:
                self.errors.append(exc)
        worker = threading.Thread(target=threaded, daemon=True)
        worker.start()
        self.workers.append(worker)

    def start(self, proc):
        if os.getpgid(proc.pid) != proc.pid:
            raise ValueError("start the player with start_new_session=True")
        self.origin = time.monotonic()
        self.probe = WindowProbe(self.conn, proc.pid, self.layout == "auto-video", self.fullscreen)
        self._launch(capture_video, self.probe, self.video, self.stop)

    def _stop(self):
        if not self.stop.is_set():
            self.stop.set()
            if self.monitor.poll() is not None:
                self.errors.append(RuntimeError("private monitor exited during playback"))
            else:
                self.monitor.terminate()
            for worker in self.workers:
                worker.join(2)
                if worker.is_alive():
                    self.errors.append(RuntimeError("sampler failed to stop"))

    def result(self):
        self._stop()
        return self.snapshot()

    def snapshot(self):
        """Report complete pulses to date without closing either stream."""
        if self.errors:
            raise self.errors[0]
        return dict(report(self.audio.copy(), self.video.copy(), self.origin), window=self.probe.last)

    def __exit__(self, *_):
        try:
            self._stop()
        finally:
            self.stack.close()


def run(args, cmd):
    layout = args.layout
    if layout == "auto":
        layout = "auto-video" if any(Path(w).name in ("play.py", "auto-ui-tool") for w in cmd[:4]) else "normal"
    with SyncProbe(layout=layout) as probe:
        with child(cmd, env={**os.environ, **probe.env}, stdout=sys.stderr) as proc:
            probe.start(proc)
            try:
                proc.wait(timeout=args.seconds)
            except subprocess.TimeoutExpired:
                pass
            return probe.result()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--layout", choices=("auto", "normal", "auto-video"), default="auto")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--seconds", type=float, default=21.0)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    cmd = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not cmd:
        parser.error("supply -- PLAYER [arguments] SYNC_CLIP")
    def interrupt(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupt)
    result = run(args, cmd)
    data = json.dumps(result, indent=2, allow_nan=False) + "\n"
    if args.output:
        args.output.write_text(data)
    print(data, end="")
    if len(result["pairs"]) < 2:
        raise SystemExit("Insufficient matched markers after startup. Check the X11 window and Pulse output.")


if __name__ == "__main__":
    main()
