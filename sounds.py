"""Chad's startup and shutdown sounds, made in code (no sound files to download).

    boot_chime()          soft rising bell chime, played when Chad starts
    shutdown_chime()      the same chime falling, played before he powers off
    announce(text)        says text in a clear "computer announcer" voice

Each returns the path to a WAV file, made the first time it's needed.
Run `python sounds.py` to hear them all.
"""

import math
import os
import struct
import subprocess
import wave
from pathlib import Path

RATE = 22050  # samples per second
SOUNDS_DIR = Path(__file__).parent / "sounds"

# Voice for the "ready" / "shutting down" announcements. Any Piper voice name
# (samples: https://rhasspy.github.io/piper-samples/), "chad" for Chad's own
# voice, or "espeak" for the old-school robot voice (sudo apt install espeak-ng).
# The announcements are made once and saved, so this costs no speed later.
ANNOUNCE_VOICE = os.getenv("ANNOUNCE_VOICE", "en_US-lessac-medium")
READY_TEXT = "Chad is ready to speak."
SHUTDOWN_TEXT = "Chad is shutting down."

# Notes of the chime (a major chord, low to high): C5, E5, G5, C6.
CHIME_NOTES = [523.25, 659.25, 783.99, 1046.50]


def _bell(freq, seconds):
    """One soft bell-like note: a few overtones that ring and fade out."""
    total = int(seconds * RATE)
    out = []
    for i in range(total):
        t = i / RATE
        tone = (math.sin(2 * math.pi * freq * t)
                + 0.35 * math.sin(2 * math.pi * freq * 2 * t) * math.exp(-t * 6)
                + 0.12 * math.sin(2 * math.pi * freq * 3 * t) * math.exp(-t * 10))
        attack = min(1.0, t / 0.01)  # quick, click-free start
        out.append(tone * attack * math.exp(-t * 3.2))
    return out


def _chime(notes, gap=0.13, ring=1.3):
    """Play the notes one after another, each left ringing under the next."""
    total = int((gap * (len(notes) - 1) + ring) * RATE)
    out = [0.0] * total
    for n, freq in enumerate(notes):
        start = int(n * gap * RATE)
        for i, sample in enumerate(_bell(freq, ring)):
            out[start + i] += sample
    peak = max(abs(x) for x in out)
    return [0.4 * x / peak for x in out]


def _write_wav(path, samples):
    path.parent.mkdir(exist_ok=True)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)  # 16-bit
        f.setframerate(RATE)
        f.writeframes(b"".join(struct.pack("<h", int(s * 32767)) for s in samples))


def _cached(name, make):
    path = SOUNDS_DIR / name
    # Rebuild if missing, or if this file changed since it was made.
    if not path.exists() or path.stat().st_mtime < Path(__file__).stat().st_mtime:
        make(path)
    return str(path)


def boot_chime() -> str:
    """Rising chime: Chad has started up."""
    return _cached("boot.wav", lambda p: _write_wav(p, _chime(CHIME_NOTES)))


def shutdown_chime() -> str:
    """Falling chime: Chad is powering off."""
    return _cached("shutdown.wav", lambda p: _write_wav(p, _chime(CHIME_NOTES[::-1])))


def announce(text: str) -> str:
    """A WAV of `text` in the announcement voice."""
    name = "say-" + "".join(c if c.isalnum() else "-" for c in text.lower()).strip("-")
    return _cached(f"{name}-{ANNOUNCE_VOICE}.wav", lambda p: _make_speech(text, p))


def _make_speech(text, path):
    path.parent.mkdir(exist_ok=True)
    if ANNOUNCE_VOICE == "espeak":
        try:
            # -s = words per minute (a little slower than normal), -p = pitch.
            subprocess.run(["espeak-ng", "-v", "en-us", "-s", "140", "-p", "45",
                            "-w", str(path), text], check=True)
            return
        except (FileNotFoundError, subprocess.CalledProcessError) as error:
            print(f"(espeak-ng didn't work, using Chad's voice: {error})")
    import voice

    name = "" if ANNOUNCE_VOICE in ("chad", "espeak") else ANNOUNCE_VOICE
    try:
        voice.speak_to_wav(text, path, name)
    except Exception as error:
        print(f"(Announcement voice {name} didn't work, using Chad's: {error})")
        voice.speak_to_wav(text, path)


if __name__ == "__main__":
    from audio import find_usb_card, play

    speaker = find_usb_card("aplay")
    print("Startup...")
    play(speaker, boot_chime())
    play(speaker, announce(READY_TEXT))
    print("Shutdown...")
    play(speaker, announce(SHUTDOWN_TEXT))
    play(speaker, shutdown_chime())
