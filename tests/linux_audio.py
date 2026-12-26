"""Capture only the player's ALSA output, without opening a physical device."""

from array import array
from contextlib import contextmanager
from dataclasses import dataclass
import math
from pathlib import Path
import sys
import tempfile


@dataclass
class AudioCapture:
    env: dict[str, str]
    pcm: bytes = b""

    def assert_tone(self) -> dict[str, float]:
        """Require a sustained 997 Hz signal in the player's 48 kHz stereo PCM."""
        samples = array("h", self.pcm)
        if sys.byteorder != "little":
            samples.byteswap()
        samples = samples[::2]  # left channel
        # Goertzel power in one frequency bin over half a second. Allow for
        # encoder delay at the start. Silence and unrelated tones must fail.
        window = 24_000
        coeff = 2 * math.cos(2 * math.pi * 997 / 48_000)
        for start in range(0, len(samples) - window + 1, window):
            prev = older = 0.0
            energy = 0
            for sample in samples[start : start + window]:
                prev, older = sample + coeff * prev - older, prev
                energy += sample * sample
            if not energy:
                continue
            rms_dbfs = 10 * math.log10(energy / (window * 32768**2))
            power = prev**2 + older**2 - coeff * prev * older
            fraction = 2 * power / (window * energy)
            if rms_dbfs > -50 and fraction >= 0.8:
                return {"rms_dbfs": round(rms_dbfs, 2), "power_997hz": round(fraction, 3)}
        raise AssertionError(f"No sustained 997 Hz tone in {len(samples)} ALSA frames")


@contextmanager
def capture_audio():
    """Pass capture.env only to the player. Check capture.assert_tone() after exit."""
    with tempfile.TemporaryDirectory(prefix="auto-video-audio-", dir="/tmp") as tmp:
        root = Path(tmp)
        pcm = root / "output.pcm"
        config = root / "asound.conf"
        # Force integer PCM even for decoders producing floats. ALSA's null
        # sink has no real-time clock, so file length is not playback time.
        config.write_text(
            'pcm.null { type null }\n'
            f'pcm.capture {{ type file slave.pcm "null" file "{pcm}" format "raw" }}\n'
            'pcm.!default { type plug slave { pcm "capture" channels 2 rate 48000 format S16_LE } }\n',
            encoding="utf-8",
        )
        capture = AudioCapture({
            "ALSA_CONFIG_PATH": str(config),
            "PIPEWIRE_RUNTIME_DIR": tmp,
            "PIPEWIRE_REMOTE": root.name,
            "PULSE_SERVER": f"unix:{tmp}/pulse",
            "JACK_DEFAULT_SERVER": root.name,
            "JACK_NO_START_SERVER": "1",
        })
        yield capture
        if pcm.is_file():
            with pcm.open("rb") as stream:
                capture.pcm = stream.read(2 * 48_000 * 4)  # first two seconds
