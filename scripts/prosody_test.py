"""Hear Chad say the same lines with different voice settings, and pick the
most natural one.

Stop Chad first (sudo systemctl stop chad), then run from the repo folder:

    .venv/bin/python scripts/prosody_test.py

Each option is numbered. Put the settings of the one you like in .env
(for example SPEED=1.1 and NOISE_W=0.5), then: sudo systemctl start chad
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from audio import find_usb_card  # noqa: E402

LINES = [
    "Honestly Shawn, that's a great question, and the answer might surprise you.",
    "The Eiffel Tower is about three hundred and thirty meters tall, which is "
    "taller than most buildings in Paris.",
]

# (label, SPEED, NOISE_SCALE, NOISE_W). None = the voice's own default.
OPTIONS = [
    ("Current settings", None, None, None),
    ("Normal speed", 1.0, None, None),
    ("A little slower", 1.15, None, None),
    ("A little slower, steadier rhythm", 1.15, None, 0.5),
    ("A little slower, steadier rhythm and tone", 1.15, 0.45, 0.5),
    ("A little slower, very steady", 1.15, 0.33, 0.3),
]


def main() -> None:
    import voice  # loads the voice once; only the settings change below

    speaker = find_usb_card("aplay")
    current = (voice.SPEED, voice.NOISE_SCALE, voice.NOISE_W)
    for number, (label, speed, noise_scale, noise_w) in enumerate(OPTIONS, 1):
        if number == 1:
            voice.SPEED, voice.NOISE_SCALE, voice.NOISE_W = current
        else:
            # None = the voice's own default (SPEED's default is 1.0).
            voice.SPEED, voice.NOISE_SCALE, voice.NOISE_W = speed, noise_scale, noise_w

        settings = f"SPEED={voice.SPEED}"
        if voice.NOISE_SCALE:
            settings += f" NOISE_SCALE={voice.NOISE_SCALE}"
        if voice.NOISE_W:
            settings += f" NOISE_W={voice.NOISE_W}"
        print(f"\n{number}. {label}   ({settings})")
        talker = voice.Talker(speaker)
        for line in LINES:
            talker.say(line)
        talker.finish()
        if number < len(OPTIONS):
            input("   Press Return for the next one...")


if __name__ == "__main__":
    main()
