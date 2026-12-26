"""Compare matched 4K marker runs from linux_benchmark.py, with one vote per round.

python3 tests/linux_rounds.py tmp/rounds --rounds 2 --output tmp/compare
Reads r1-auto/auto.json, r1-mpv/mpv.json, r1-vlc/vlc.json, etc.
Use --checkpoint 185 for *only* the matching -185.json snapshots.
Use --retry r1-auto=r1-auto-retry to select a replacement explicitly.
"""
import argparse
import csv
import json
from pathlib import Path
import statistics

from linux_benchmark import continuity_error, summary
from sync_probe import p95

PLAYERS = ("auto", "mpv", "vlc")
FIELDS = ("wall time screen_on screen_off_test swap_mode cpu gpu decoder player_sm player_decoder dropped decoder_dropped vo_delayed "
          "displayed audio_lost audio_played avsync hwdec renderer video_format out_format hw_format "
          "vulkan_direct interop gpu_api controls_idle gamma primaries hdr_requested target_hint vo_retries").split()


def ui_rates(log, start, end):
    """Restrict optional cumulative counters to the measured media interval."""
    if not log.exists():
        return None
    first = last = clock = None
    with log.open(errors="replace") as lines:
        for line in lines:
            if line.startswith("[auto-video] {"):
                clock = json.loads(line.split(" ", 1)[1]).get("time")
            if line.startswith("[auto-video-ui] {") and clock is not None:
                if clock > end:
                    break
                if clock >= start:
                    last = json.loads(line.split(" ", 1)[1])
                    if first is None:
                        first = last
    if first is None or last["wall_s"] <= first["wall_s"]:
        return None
    elapsed = last["wall_s"] - first["wall_s"]
    counters = ("events", "views", "layouts", "draws", "polls", "progress", "view_ms")
    if "inline_progress" in first and "inline_progress" in last:
        counters += ("inline_progress",)
    rates = {k: round((last[k] - first[k]) / elapsed, 4) for k in counters}
    return dict(first=first, last=last, per_s=rates)


def read_run(folder, player, target, warmup, checkpoint):
    file = folder / (f"{player}-{target}.json" if checkpoint else f"{player}.json")
    if not file.exists():
        raise ValueError(f"missing {file.name}")
    report = json.loads(file.read_text())
    if (report["name"], report["target"], report["warmup"]) != (player, target, warmup):
        raise ValueError("wrong player, duration or warmup")
    saved = report["summary"]
    if not report["passed"] or not saved["reached_target"] or "error" in saved:
        raise ValueError(saved.get("error", "run did not reach target"))
    rows, sync = report["samples"], report["sync"]
    if not sync or not sync.get("window") or not report["marker_coverage_ok"]:
        raise ValueError("missing window or marker coverage")
    if reason := continuity_error(rows, warmup, True, sync):
        raise ValueError(reason)
    stats = summary(rows, warmup)
    if "error" in stats or any(saved.get(k) != v for k, v in stats.items()):
        raise ValueError("playback summary differs from samples")
    if (stats["start"] > warmup + 4 or not target - 1 <= stats["end"] <= target + 4 or
            stats["cpu"]["n"] != stats["samples"] or "dropped" not in stats):
        raise ValueError("incomplete measurement interval or counters")
    if player != "vlc" and (not report["direct_requested"] or stats.get("direct_samples") != stats["samples"]):
        raise ValueError("Vulkan Video direct playback not confirmed")
    steady = [row for row in rows if row.get("time") is not None and row["time"] >= warmup]
    if any(not row.get("window_size") for row in steady):
        raise ValueError("missing UHD window dimensions")
    if any(b["dropped"] < a["dropped"] for a, b in zip(steady, steady[1:])):
        raise ValueError("dropped frame counter reset")

    pairs = sync.pop("pairs")
    first = sync.pop("first_pair_excluded")
    offsets = [pair["audio_minus_video_ms"] for pair in pairs]
    if (not first or len(pairs) + 1 < max(4, int(target * 0.45)) or
            sync["flash_count"] - sync["unmatched_flashes"] != len(pairs) + 1 or
            sync["beep_count"] - sync["unmatched_beeps"] != len(pairs) + 1 or
            round(statistics.median(offsets), 2) != sync["median_audio_minus_video_ms"] or
            p95(list(map(abs, offsets))) != sync["p95_abs_ms"]):
        raise ValueError("marker summary differs from pairs or coverage too low")
    for pair in [first, *pairs]:
        # The recorded clock values have already been rounded to 0.1 ms.
        if abs(1000 * (pair["beep_s"] - pair["flash_s"]) - pair["audio_minus_video_ms"]) > 0.11:
            raise ValueError("marker offsets disagree with timestamps")
    sync["matched_after_first"] = len(pairs)
    info = dict(source=folder.name, baseline=json.loads((folder / "baseline.json").read_text()),
                playback=stats, sync=sync)
    if player == "auto":
        info["ui"] = ui_rates(folder / "auto.log", stats["start"], stats["end"])
        info["vo_retries"] = max((row.get("vo_retries", 0) for row in steady), default=0)
        if "shutdown" in report:
            info["shutdown"] = report["shutdown"]
            if not report["shutdown"]["wm_delete"] or report["shutdown"]["status"] != 0:
                raise ValueError("window shutdown failed")
    return info, rows, [first, *pairs]


def aggregate(runs):
    """Unweighted means of complete rounds. Missing GPU readings stay missing."""
    def describe(values):
        return dict(mean=round(statistics.mean(values), 3), min=min(values), max=max(values), n=len(values))

    output = {}
    for key in ("cpu", "gpu", "decoder", "player_sm", "player_decoder"):
        values = [r["playback"][key]["mean"] for r in runs if key in r["playback"]]
        if values:
            output[key] = describe(values)
    for key in ("startup_dropped", "dropped"):
        output[key] = sum(r["playback"][key] for r in runs)
    output["per_run_p95_abs_ms"] = describe([r["sync"]["p95_abs_ms"] for r in runs])
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--output", type=Path, required=True, help="output path prefix")
    parser.add_argument("--rounds", type=int, required=True)
    parser.add_argument("--players", nargs="+", choices=PLAYERS, default=PLAYERS)
    parser.add_argument("--warmup", type=int, default=15)
    parser.add_argument("--screen-off", action="store_true", help="only aggregate confirmed DPMS-off trials")
    duration = parser.add_mutually_exclusive_group()
    duration.add_argument("--seconds", type=int, default=478)
    duration.add_argument("--checkpoint", type=int)
    parser.add_argument("--retry", action="append", default=[], metavar="RUN=DIR")
    args = parser.parse_args(argv)
    target = args.seconds if args.checkpoint is None else args.checkpoint
    if args.rounds < 1 or args.warmup < 0 or target < args.warmup + 4:
        parser.error("require positive rounds and at least four seconds after warmup")
    if len(set(args.players)) != len(args.players):
        parser.error("duplicate player")
    rounds = range(1, args.rounds + 1)
    slots = {f"r{i}-{player}" for i in rounds for player in args.players}
    retries = {}
    for choice in args.retry:
        slot, _, value = choice.partition("=")
        if (slot not in slots or slot in retries or not value or Path(value).name != value or
                value == ".." or value in slots or value in retries.values()):
            parser.error(f"invalid or duplicate replacement {choice}")
        retries[slot] = value

    runs, rejected, complete, seen = {}, {}, [], set()
    samples = [["run", *FIELDS, "surface_width", "surface_height", "window_width", "window_height"]]
    markers = [["run", "flash_s", "beep_s", "audio_minus_video_ms", "excluded_first"]]
    for i in rounds:
        for player in args.players:
            slot = f"r{i}-{player}"
            folder = args.root / retries.get(slot, slot)
            try:
                if folder.resolve() in seen:
                    raise ValueError("benchmark directory already counted")
                info, rows, pairs = read_run(folder, player, target, args.warmup, args.checkpoint)
                if any(row.get("screen_off_test", False) != args.screen_off for row in rows):
                    raise ValueError("different display power profile")
                if args.screen_off and player == "auto" and info["playback"].get("swap_mode") != "immediate":
                    raise ValueError("immediate Vulkan mode not confirmed")
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                rejected[slot] = dict(source=folder.name, reason=str(exc))
                continue
            seen.add(folder.resolve())
            runs[slot] = info
            for row in rows:
                samples.append([slot, *(row.get(k) for k in FIELDS), *(row.get("surface") or ["", ""]),
                                *(row.get("window_size") or ["", ""])])
            for j, pair in enumerate(pairs):
                markers.append([slot, pair["flash_s"], pair["beep_s"], pair["audio_minus_video_ms"], int(j == 0)])
        if all(f"r{i}-{player}" in runs for player in args.players):
            complete.append(i)
    matched = {player: aggregate([runs[f"r{i}-{player}"] for i in complete])
               for player in args.players if complete}
    data = dict(target_s=target, warmup_s=args.warmup, screen_off=args.screen_off, checkpoint=args.checkpoint, retries=retries,
                complete_rounds=complete, matched=matched, rejected=rejected, runs=runs)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    Path(f"{args.output}.json").write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
    for label, table in (("samples", samples), ("sync", markers)):
        with Path(f"{args.output}-{label}.csv").open("w", newline="") as out:
            csv.writer(out, lineterminator="\n").writerows(table)
    print(json.dumps(dict(complete_rounds=complete, matched=matched, rejected=rejected), indent=2))
    return int(bool(rejected))


if __name__ == "__main__":
    raise SystemExit(main())
