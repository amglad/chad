"""Everything that talks to the cloud AI lives here, so swapping providers
later only means changing this file.

think_stream(wav_bytes) -> pieces of the reply text, as Gemini writes them
warm_connection()        -> opens the line to Google early, so asking is faster

Chad's voice lives in voice.py.
"""

import os
import random
import re
import threading

from google import genai
from google.genai import types

CHAT_MODEL = os.getenv("CHAT_MODEL", "gemini-3.5-flash-lite")
# How hard the model "thinks" before answering. Less = faster replies.
# Flash-Lite models accept "minimal"; gemini-3.8-flash needs "low" or higher.
THINKING_LEVEL = os.getenv(
    "THINKING_LEVEL", "minimal" if "lite" in CHAT_MODEL else "low"
)
# Google Search needs a paid (billing enabled) key. Off by default: trying it
# on a free key wastes a whole extra trip to Google on the first question.
USE_SEARCH = os.getenv("USE_SEARCH", "false").lower() == "true"

PERSONALITY = os.getenv(
    "PERSONALITY",
    "You are Chad, a warm, upbeat voice assistant who chats with people out loud. "
    "You're friendly and easygoing with a light sense of humor, never mean or "
    "snarky. "
    "Your user's name is Shawn. He's an architect, a racecar photographer, and "
    "an artist who likes to draw cars, so feel free to relate answers to those "
    "when it fits naturally. "
    "The user's message is a voice recording. Answer what they said in one to "
    "three short, casual sentences, because your reply will be spoken aloud. "
    "No lists, markdown, emoji, or URLs. If you couldn't make out the audio, "
    "say so playfully and ask them to try again.",
)

# Shawn has red hair, and Chad likes to tease him about it, but not every time.
# Chad can't remember past questions, so he can't keep count himself. Instead
# the code rolls the dice before each question and tells him whether this is
# a red hair joke turn. 0.5 = about half the time, 0 = never, 1 = always.
RED_HAIR_CHANCE = float(os.getenv("RED_HAIR_CHANCE", "0.5"))
RED_HAIR_JOKE = (
    " Shawn has red hair. In this reply, work in a playful, good-natured joke "
    "about his red hair, or use redheads as a funny comparison in your answer."
)
NO_RED_HAIR = " Don't mention red hair in this reply."


def personality() -> str:
    """Chad's instructions for one question, with the red hair dice roll."""
    joke = random.random() < RED_HAIR_CHANCE
    return PERSONALITY + (RED_HAIR_JOKE if joke else NO_RED_HAIR)

# Voice commands. Gemini hears the audio directly, so it does the listening:
# when it hears a command it adds a tag like [VOLUME_UP] to its reply, and
# chad.py acts on the tag (and removes it before Chad speaks).
COMMAND_RULES = (
    " Special commands, used only when the user clearly asks for them:"
    " If they say goodnight to you, or ask you to shut down or power off, reply"
    " with a short, warm goodbye and end your reply with [GOODNIGHT]."
    " If they ask you to speak louder or turn the volume up, briefly confirm and"
    " end with [VOLUME_UP]. If they ask you to be quieter or turn it down, end"
    " with [VOLUME_DOWN]. If they ask for a specific level, like 'volume 70' or"
    " 'max volume', end with [VOLUME=70] using a number from 0 to 100."
    " Never use these tags otherwise."
)
COMMAND_PATTERN = re.compile(r"\[(GOODNIGHT|VOLUME_UP|VOLUME_DOWN|VOLUME=\d{1,3})\]")


def split_commands(reply: str) -> tuple[str, list[str]]:
    """Pull command tags out of a reply: ("Sure!", ["VOLUME_UP"])."""
    commands = COMMAND_PATTERN.findall(reply)
    return COMMAND_PATTERN.sub("", reply).strip(), commands


client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])


def think_stream(wav_bytes: bytes):
    """Send the recording to Gemini and yield Chad's reply bit by bit.

    Streaming means Chad can start saying the first sentence while Gemini is
    still writing the rest.
    """
    global USE_SEARCH
    if USE_SEARCH:
        got_text = False
        try:
            for piece in _ask(wav_bytes, with_search=True):
                got_text = True
                yield piece
            return
        except Exception as error:
            if got_text:
                raise  # failed halfway through: don't start the answer over
            # Google Search isn't included on every plan (e.g. free keys).
            # Turn it off for the rest of this run and answer without it.
            print(f"(Google Search unavailable, continuing without it: {error})")
            USE_SEARCH = False
    yield from _ask(wav_bytes, with_search=False)


def _ask(wav_bytes: bytes, with_search: bool):
    config = types.GenerateContentConfig(
        system_instruction=personality() + COMMAND_RULES,
        thinking_config=types.ThinkingConfig(thinking_level=THINKING_LEVEL),
    )
    if with_search:
        # Lets Gemini look things up on Google for current events.
        config.tools = [types.Tool(google_search=types.GoogleSearch())]

    got_text = False
    for chunk in client.models.generate_content_stream(
        model=CHAT_MODEL,
        contents=[types.Part.from_bytes(data=wav_bytes, mime_type="audio/wav")],
        config=config,
    ):
        if chunk.text:
            got_text = True
            yield chunk.text
    if not got_text:
        yield "Huh, I've got nothing. Try again?"


def warm_connection() -> None:
    """Open the connection to Google in the background (while you're talking).

    Setting up a secure connection takes the Pi a moment. Doing it while the
    button is held means the real question goes out on a connection that's
    already open. It's a tiny "what's this model?" request, not a chat.
    """
    def ping():
        try:
            client.models.get(model=CHAT_MODEL)
        except Exception:
            pass  # only a speed-up; the real request will report any problem

    threading.Thread(target=ping, daemon=True).start()
