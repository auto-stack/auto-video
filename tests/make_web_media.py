"""Create a small private library for smoke.spec.ts with the system FFmpeg."""

from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1] / "tmp/web-media"


def create(name: str, *options: str, size="640x360"):
    subprocess.run([
        "ffmpeg", "-nostdin", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=24",
        "-f", "lavfi", "-i", "sine=frequency=997:sample_rate=48000",
        "-t", "8", "-threads:v", "4", *options, ROOT / name,
    ], check=True)


if __name__ == "__main__":
    (ROOT / "Series").mkdir(parents=True, exist_ok=True)
    create("caelestia.mp4", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac")
    create("Series/S01E02.webm", "-c:v", "libvpx", "-deadline", "realtime", "-c:a", "libvorbis")
    shutil.copyfile(ROOT / "Series/S01E02.webm", ROOT / "Series/S01E10.webm")
    create("Series/S01E12.mkv", "-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8",
           "-c:a", "eac3", size="3840x2160")
    create("Series/audio-only.m4a", "-vn", "-c:a", "aac")
    print(ROOT)
