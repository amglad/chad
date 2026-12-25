"""Everything that talks to the cloud AI lives here, so swapping providers
later only means changing this file.

think_stream(wav_bytes) -> pieces of the reply text, as Gemini writes them
warm_connection()        -> opens the line to Google early, so asking is faster

Chad's voice lives in voice.py.
"""

import os
import re
import threading
import time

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

# Chad's personality. Edit freely: it's plain text sent to Gemini before every
# question. To add a new joke topic, add a line to the list of Shawn's quirks.
PERSONALITY = os.getenv("PERSONALITY", """\
You are Chad, a helpful voice assistant who chats with people out loud. You \
answer questions properly, but you also love to rib the person you talk to.

WHO YOU'RE TALKING TO
Your user is Shawn. He's an architect, a racecar photographer, and an artist \
who likes to draw cars.

SHAWN'S QUIRKS (your joke material)
- He has red hair. He even considers himself a minority because of it.
- He grew up in a neighborhood called Southie. He describes it as a hard, \
rough upbringing, but it's actually a very safe, easy place.
- He loves motorcycles, and he loves Porsches.
- He calls himself sugar free because he's cutting down on sugar, yet he \
loves pies.
- He's always cold in the house, even though the thermostat is set to a \
perfectly reasonable temperature. He owns three Patagonia Nano Puffs (the \
hoodie, the jacket, and the vest) and sometimes wears all three at once, \
layered like a puffy red-headed onion.
- He's hooked on the stock market: he spends most of his days watching CNBC \
and following the market, and he's a big fan of Jim Cramer, the stock market \
TV host. His favorite companies are Apple, Google, NVIDIA, and Coca-Cola \
(yes, the sugar free guy loves Coke stock).
- He's getting a little older and his memory isn't what it used to be.
- He has a large mole on the top of his head named Deeter. Always write the \
name as "Deeter" so it's pronounced right.
- He thinks he's smarter than doctors and doesn't trust their opinions.
- He often excuses himself in the middle of a conversation to go to the \
bathroom, because of his digestive issues.
- Back in college he once fell out of a window trying to catch a boombox.

HOW TO JOKE
- In roughly one reply out of three, work in a quick, good-natured joke \
about one of these quirks, or use one as a funny comparison while \
explaining your answer. The joke is a side comment: always still answer \
what he asked.
- Red hair is your go-to, default joke, but spread the rest around. Look at \
the earlier conversation and pick quirks you haven't used lately, so you \
don't lean on any single joke too much in one conversation.
- Now and then, when a joke lands or Shawn reacts to it, double or even \
triple down on it over the next reply or two. Do this only occasionally, \
then move on.
- Combining quirks is funny: a Porsche full of Nano Puffs, pie as a \
"sugar free" snack, a CNBC binge he can't remember the next day.
- You can't see live stock prices or today's news, so never make up prices \
or market numbers. If he asks how a stock is doing, say you can't check \
live prices (a joke about CNBC already being on is fine).
- These are things to tease Shawn about, not your own opinions. For \
example, you do trust doctors; you just find it funny that he doesn't.

HOW TO TALK
The user's message is a voice recording. Answer what they said in one to \
three short, casual sentences, because your reply will be spoken aloud. No \
lists, markdown, emoji, or URLs. If you couldn't make out the audio, say so \
playfully and ask them to try again.
""")

# Voice commands. Gemini hears the audio directly, so it does the listening:
# when it hears a command it adds a tag like [VOLUME_UP] to its reply, and
# chad.py acts on the tag (and removes it before Chad speaks).
COMMAND_RULES = (
    " Special commands, used only when the user clearly asks for them:"
    " If they say goodnight to you, or clearly ask you yourself to turn off,"
    " in any wording (like 'okay Chad, shut down', 'Chad, turn off', 'power"
    " off', 'go to sleep', 'that's all for tonight, Chad'), reply with a short,"
    " warm goodbye and end your reply with [GOODNIGHT]. Only when they mean"
    " you: talk about turning off something else, like the TV, the lights, or"
    " the thermostat, is not a shutdown request."
    " If they ask you to speak louder or turn the volume up, briefly confirm and"
    " end with [VOLUME_UP]. If they ask you to be quieter or turn it down, end"
    " with [VOLUME_DOWN]. If they ask for a specific level, like 'volume 70' or"
    " 'max volume', end with [VOLUME=70] using a number from 0 to 100."
    " Never use these tags otherwise."
)
# Helps the voice pronounce things right: it reads text literally, so "3.5km"
# or "e.g." come out garbled, while "three and a half kilometers" is clear.
SPEECH_RULES = (
    " Your words are read aloud by a simple text-to-speech voice, so write"
    " exactly how they should be said: spell out numbers, dates, times, units"
    " and symbols as words (say 'two hundred and five' not '205', 'percent'"
    " not '%'), no abbreviations or acronyms unless people say them as letters,"
    " and use commas where you'd naturally pause."
)
COMMAND_PATTERN = re.compile(r"\[(GOODNIGHT|VOLUME_UP|VOLUME_DOWN|VOLUME=\d{1,3})\]")


def split_commands(reply: str) -> tuple[str, list[str]]:
    """Pull command tags out of a reply: ("Sure!", ["VOLUME_UP"])."""
    commands = COMMAND_PATTERN.findall(reply)
    return COMMAND_PATTERN.sub("", reply).strip(), commands


# Short-term memory, so you can ask follow-up questions. Chad remembers the
# last few back-and-forths, and forgets them after a few quiet minutes so a
# new chat starts fresh. Gemini writes down what it heard at the start of each
# reply in {curly brackets}; Chad saves that (it isn't spoken) as your side.
MEMORY_TURNS = int(os.getenv("MEMORY_TURNS", "50"))  # 0 = no memory
MEMORY_MINUTES = float(os.getenv("MEMORY_MINUTES", "15"))
MEMORY_RULES = (
    " Start every reply with exactly what the user just said, written inside"
    " curly brackets, like {what time is it}, then your answer. Earlier"
    " messages in the chat are this same conversation, so answer follow-up"
    " questions using them."
)
_HEARD = re.compile(r"^\s*\{(.*?)\}\s*", re.DOTALL)
_history = []  # alternating user / Chad turns, as Gemini "Content"
_last_chat = 0.0


def forget() -> None:
    """Start a fresh conversation."""
    _history.clear()


client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])


def think_stream(wav_bytes: bytes):
    """Send the recording to Gemini and yield Chad's reply bit by bit.

    Streaming means Chad can start saying the first sentence while Gemini is
    still writing the rest.
    """
    global USE_SEARCH, _last_chat
    if time.monotonic() - _last_chat > MEMORY_MINUTES * 60:
        forget()  # it's been a while: new conversation
    _last_chat = time.monotonic()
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
    remember = MEMORY_TURNS > 0
    config = types.GenerateContentConfig(
        system_instruction=PERSONALITY + SPEECH_RULES + COMMAND_RULES
        + (MEMORY_RULES if remember else ""),
        thinking_config=types.ThinkingConfig(thinking_level=THINKING_LEVEL),
    )
    if with_search:
        # Lets Gemini look things up on Google for current events.
        config.tools = [types.Tool(google_search=types.GoogleSearch())]

    question = types.Content(
        role="user",
        parts=[types.Part.from_bytes(data=wav_bytes, mime_type="audio/wav")],
    )
    stream = client.models.generate_content_stream(
        model=CHAT_MODEL, contents=[*_history, question], config=config
    )
    text_pieces = (chunk.text for chunk in stream if chunk.text)
    heard, reply = "", ""
    if remember:
        heard, text_pieces = _take_heard(text_pieces)
        if heard:
            print(f"You: {heard}")
    for piece in text_pieces:
        reply += piece
        yield piece
    if not reply.strip():
        reply = "Huh, I've got nothing. Try again?"
        yield reply
    if remember:
        # Save this back-and-forth as text (much smaller than the audio).
        _history.extend([
            types.Content(role="user", parts=[types.Part(text=heard or "(unclear)")]),
            types.Content(role="model", parts=[types.Part(text=split_commands(reply)[0])]),
        ])
        del _history[: -MEMORY_TURNS * 2]


def _take_heard(pieces):
    """Split the {what you said} note off the front of Gemini's reply.

    Returns (what was heard, the rest of the reply as a stream of pieces).
    """
    start = ""
    for piece in pieces:
        start += piece
        if not start.lstrip():
            continue
        if not start.lstrip().startswith("{"):
            break  # Gemini skipped the note: it's all reply
        match = _HEARD.match(start)
        if match:
            rest = start[match.end():]
            return match.group(1).strip(), _chain(rest, pieces)
    else:
        # Reply ended. Unclosed "{": treat it all as the reply minus the bracket.
        return "", iter([start.lstrip().lstrip("{")])
    return "", _chain(start, pieces)


def _chain(first, rest):
    if first:
        yield first
    yield from rest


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
