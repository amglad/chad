"""Hear Chad say the same lines with different voice settings, and pick the
most natural one.

Stop Chad first (sudo systemctl stop chad), then run from the repo folder:

    .venv/bin/python scripts/prosody_test.py

Each option is numbered. Put the settings of the one you like in .env
(for example SPEED=1.1 and NOISE_W=0.5), then: sudo systemctl start chad
"""

import os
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
    speaker = find_usb_card("aplay")
    for number, (label, speed, noise_scale, noise_w) in enumerate(OPTIONS, 1):
        for key, value in [("SPEED", speed), ("NOISE_SCALE", noise_scale),
                           ("NOISE_W", noise_w)]:
            if value is not None:
                os.environ[key] = str(value)
            elif number > 1:
                os.environ.pop(key, None)  # back to the voice's own default
        sys.modules.pop("voice", None)  # reload so it picks up the settings
        import voice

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
