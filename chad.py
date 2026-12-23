"""Chad: hold the button, ask a question, let go, and Chad answers out loud.

Run from the repo folder with the venv on:  python chad.py   (Ctrl+C to quit)
"""

import subprocess
import time

from dotenv import load_dotenv

load_dotenv()  # read GEMINI_API_KEY etc. from .env before brain.py needs them

import net  # noqa: E402,F401  (faster, IPv4-only address lookups for Gemini and Edge)

from gpiozero import Button  # noqa: E402

import audio  # noqa: E402
import brain  # noqa: E402
import sounds  # noqa: E402
import voice  # noqa: E402

BUTTON_PIN = 17      # GPIO17 = physical pin 11
MIN_SECONDS = 0.4    # ignore accidental taps
VOLUME_STEP = 15    # how much "louder" / "quieter" changes the volume
QUESTION_WAV = "/tmp/chad_question.wav"


def shut_down(speaker: int) -> None:
    """Announce the shutdown, play the shutdown chime and power off the Pi safely."""
    print("Goodnight! Shutting down...")
    subprocess.run(["sync"])  # make sure everything is written to the SD card
    audio.play(speaker, sounds.announce(sounds.SHUTDOWN_TEXT))
    audio.play(speaker, sounds.shutdown_chime())
    # -n: fail instead of waiting for a password nobody can type.
    result = subprocess.run(["sudo", "-n", "systemctl", "poweroff"])
    if result.returncode != 0:
        print("Couldn't power off (sudo needs a password?). Staying on.")
        return
    raise SystemExit(0)


def change_volume(speaker: int, command: str) -> None:
    """Handle VOLUME_UP, VOLUME_DOWN and VOLUME=NN commands."""
    current = audio.get_volume(speaker)
    if command == "VOLUME_UP":
        new = current + VOLUME_STEP
    elif command == "VOLUME_DOWN":
        new = current - VOLUME_STEP
    else:  # "VOLUME=70"
        new = int(command.split("=")[1])
    new = audio.set_volume(speaker, max(new, 10))  # never fully silent by voice
    print(f"Volume {current}% -> {new}%")


def answer(speaker: int, question: bytes) -> list[str]:
    """Ask Gemini and speak the reply sentence by sentence as it streams in.

    Returns the voice commands (like "GOODNIGHT") found in the reply.
    """
    t0 = time.monotonic()
    talker = voice.Talker(speaker)
    found = []
    first_text = None
    try:
        for sentence in voice.sentences(brain.think_stream(question)):
            first_text = first_text or time.monotonic()
            sentence, commands = brain.split_commands(sentence)
            for command in commands:
                if command.startswith("VOLUME"):
                    change_volume(speaker, command)
            found += commands
            if sentence:
                print(f"Chad: {sentence}")
                talker.say(sentence)
    finally:
        talker.finish()  # wait until he's done talking
    if first_text and talker.started_at:
        print(f"(Gemini {first_text - t0:.1f}s, first word {talker.started_at - t0:.1f}s, "
              f"all done {time.monotonic() - t0:.1f}s)")
    return found


def main() -> None:
    mic = audio.find_usb_card("arecord")
    speaker = audio.find_usb_card("aplay")
    button = Button(BUTTON_PIN, bounce_time=0.05)
    recorder = audio.Recorder(mic, QUESTION_WAV)
    audio.restore_volume(speaker)
    print("Loading voice...")
    voice.warm_up()  # slow, so do it once now instead of on the first answer
    brain.warm_connection()

    print(f"Chad is ready (chat: {brain.CHAT_MODEL}). Hold the button and talk.")
    audio.play(speaker, sounds.boot_chime())
    audio.play(speaker, sounds.announce(sounds.READY_TEXT))
    while True:
        button.wait_for_press()
        recorder.start()
        brain.warm_connection()  # get the line to Google ready while you talk
        started = time.monotonic()
        print("Listening...")

        button.wait_for_release()
        recorder.stop()
        if time.monotonic() - started < MIN_SECONDS:
            print("Too short, ignored.")
            continue

        if not recorder.ok():
            # The mic didn't record (e.g. not ready yet just after boot).
            print("The microphone didn't record anything. Try again.")
            continue

        try:
            print("Thinking...")
            with open(QUESTION_WAV, "rb") as f:
                question = f.read()
            commands = answer(speaker, question)
            if "GOODNIGHT" in commands:
                shut_down(speaker)
        except Exception as error:
            # Keep Chad running even if one request fails (Wi-Fi blip, quota, ...).
            print(f"Something went wrong: {error}")
        print("Ready.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nBye!")
