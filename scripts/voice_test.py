"""Hear Chad's voice options and see how fast the Pi makes each one.

Stop Chad first (sudo systemctl stop chad), then run from the repo folder with
the venv on:

    python scripts/voice_test.py                      # try the plain male voices
    python scripts/voice_test.py en_US-joe-medium     # try just one
    SPEED=1.3 python scripts/voice_test.py            # try a slower speed

"speed-up" is how many times faster than real time the Pi made the audio.
Above 1.0 means Chad never has to pause between sentences to catch up.
Put the one you like in .env as PIPER_VOICE=...
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from audio import find_usb_card  # noqa: E402

VOICES = sys.argv[1:] or [
    "en_US-ryan-medium",
    "en_US-joe-medium",
    "en_US-john-medium",
    "en_US-bryce-medium",
    "en_US-norman-medium",
    "en_GB-alan-medium",
    "en_US-ryan-low",
]
SENTENCES = [
    "Hey there, I'm Chad.",
    "The moon is about two hundred and thirty eight thousand miles away, give or take.",
]


def main() -> None:
    speaker = find_usb_card("aplay")
    for name in VOICES:
        import gc

        import voice

        # Swap in this voice, and free the last one first: the Pi only has
        # room in memory for one voice at a time.
        voice.PIPER_VOICE = name
        voice._piper_voice = None
        gc.collect()

        print(f"\n=== {name} (speed {voice.SPEED}, effect {voice.VOICE_EFFECT}) ===")
        try:
            voice.load_voice()
        except Exception as error:
            print(f"Couldn't load it: {error}")
            continue
        rate = voice.sample_rate()
        talker = voice.Talker(speaker)
        for sentence in SENTENCES:
            start = time.monotonic()
            audio = voice.make_audio(sentence, rate)
            took = time.monotonic() - start
            seconds = len(audio) / 2 / rate
            print(f"  {seconds:.1f}s of speech made in {took:.1f}s "
                  f"(speed-up {seconds / took:.1f}x)")
            talker.say(sentence)
        talker.finish()


if __name__ == "__main__":
    main()
