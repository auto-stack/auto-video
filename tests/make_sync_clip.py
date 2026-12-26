"""Produce a small, repeatable UHD marker clip for player sync measurements."""
import argparse
from pathlib import Path
import subprocess


def make_clip(output: Path, transfer: str, seconds: int):
    # One white rectangle and one burst of 997 Hz at each odd whole second.
    # The marks have the same media timestamp. No external soundtrack.
    filt = ("drawbox=x=iw*0.4:y=ih*0.4:w=iw*0.2:h=ih*0.2:color=black:t=fill,"
            "drawbox=x=iw*0.4:y=ih*0.4:w=iw*0.2:h=ih*0.2:color=white:t=fill:"
            "enable='gte(mod(t,2),1)*lt(mod(t,2),1.16)',format=yuv420p10le")
    subprocess.run([
        "ffmpeg", "-v", "error", "-nostdin", "-y",
        "-f", "lavfi", "-i", "smptebars=s=3840x2160:r=25",
        "-f", "lavfi", "-i", "aevalsrc=0.15*sin(2*PI*997*t)*between(mod(t\\,2)\\,1\\,1.16):s=48000",
        "-t", str(seconds), "-vf", filt,
        "-c:v", "libx265", "-preset", "ultrafast", "-profile:v", "main10",
        "-x265-params", "pools=6:frame-threads=3:log-level=error:keyint=50",
        "-colorspace", "bt2020nc", "-color_primaries", "bt2020", "-color_trc", transfer,
        "-c:a", "aac", "-ac", "2", "-movflags", "+faststart", str(output),
    ], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--seconds", type=int, default=24)
    parser.add_argument("--transfer", choices=["smpte2084", "arib-std-b67"], default="smpte2084")
    args = parser.parse_args()
    make_clip(args.output, args.transfer, args.seconds)
