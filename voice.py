"""Chad's voice: turns reply text into speech and plays it, one sentence at a time.

Chad starts talking as soon as the first sentence of his reply arrives. While
he says that sentence, the next one is being made in the background, so you
don't wait for the whole answer to be turned into audio first.

    talker = Talker(speaker_card)
    talker.say("Hello there.")       # call once per sentence, as they arrive
    talker.say("How are you?")
    talker.finish()                  # wait until he has finished talking

The voice is made on the Pi itself with Piper (free, offline). Settings come
from .env (see .env.example).
"""

import asyncio
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# Piper voice (samples: https://rhasspy.github.io/piper-samples/). Plain male
# voices: en_US-ryan-medium, en_US-joe-medium, en_US-john-medium,
# en_US-bryce-medium, en_US-norman-medium, en_GB-alan-medium.
# "-low" voices are a bit faster on a Pi 3 but sound rougher.
# Try them all with: python scripts/voice_test.py
PIPER_VOICE = os.getenv("PIPER_VOICE", "en_US-ryan-medium")
SPEED = float(os.getenv("SPEED", "1.3"))  # bigger = slower speech (1.0 = Piper's normal)
PAUSE = float(os.getenv("PAUSE", "0.25"))  # seconds of quiet between sentences
# How much natural variation Piper adds. Leave blank for the voice's own
# defaults (about 0.667 and 0.8). Lower NOISE_W = steadier rhythm and stress;
# lower NOISE_SCALE = steadier, flatter tone. Try them with:
#     python scripts/prosody_test.py
NOISE_SCALE = float(os.getenv("NOISE_SCALE") or 0) or None
NOISE_W = float(os.getenv("NOISE_W") or 0) or None


def synthesis_config():
    from piper import SynthesisConfig

    return SynthesisConfig(
        length_scale=SPEED, noise_scale=NOISE_SCALE, noise_w_scale=NOISE_W
    )
VOICES_DIR = Path(__file__).parent / "voices"

# Optional sound effect, applied with sox to each sentence. "none" = his
# natural voice. Pick a preset name or write your own sox effect list.
# "pitch" is in cents (100 = one semitone).
EFFECT_PRESETS = {
    "none": "",
    "lower": "pitch -150",  # same voice, a little deeper, no echo
    "alien": "pitch -250 flanger 0 2 0 71 0.5 sine 25 linear "
             "chorus 0.6 0.9 50 0.4 0.25 2 -t",
    "deep": "pitch -500 phaser 0.89 0.85 1 0.24 2 -t reverb 30",
    "warble": "pitch -300 tremolo 5 30 echo 0.8 0.7 40 0.25",
    "squeaky": "pitch 400 chorus 0.6 0.9 50 0.4 0.25 2 -t",
    "wobbly": "pitch 500 tremolo 6 40 chorus 0.6 0.9 50 0.4 0.25 2 -t",
    "tiny": "pitch 700 echo 0.8 0.8 20 0.3",
}
VOICE_EFFECT = os.getenv("VOICE_EFFECT", "none")

# Which engine makes Chad's voice:
#   "edge"  = Microsoft Edge's free online voices (natural, needs internet and
#             ffmpeg). If it fails, Chad uses Piper for that sentence.
#   "piper" = the offline Piper voice above.
TTS_ENGINE = os.getenv("TTS_ENGINE", "edge")
# Edge voice. Natural male US voices: en-US-GuyNeural, en-US-AndrewNeural,
# en-US-BrianNeural, en-US-ChristopherNeural, en-US-EricNeural.
# List them all with: .venv/bin/edge-tts --list-voices
EDGE_VOICE = os.getenv("EDGE_VOICE", "en-US-GuyNeural")
EDGE_PARALLEL = int(os.getenv("EDGE_PARALLEL", "3"))  # sentences fetched at once
EDGE_RATE = os.getenv("EDGE_RATE", "-5%")  # talking speed: "-10%" = slower, "+10%" = faster

_piper_voice = None
_DONE = object()  # marks the end of a reply in the queues


def _load_piper(name: str):
    """Load a Piper voice by name, downloading it the first time."""
    from piper import PiperVoice

    model = VOICES_DIR / f"{name}.onnx"
    if not model.exists():
        print(f"Downloading Piper voice {name} (one time only)...")
        subprocess.run(
            [sys.executable, "-m", "piper.download_voices", name,
             "--data-dir", str(VOICES_DIR)],
            check=True,
        )
    return PiperVoice.load(str(model))


def load_voice():
    """Load Chad's Piper voice. Slow, so do it once."""
    global _piper_voice
    if _piper_voice is None:
        _piper_voice = _load_piper(PIPER_VOICE)
        # Make one throwaway word so the first real answer isn't extra slow.
        list(_piper_voice.synthesize("Hi."))
    return _piper_voice


def speak_to_wav(text: str, path, voice_name: str = "") -> None:
    """Save `text` as a WAV file, in Chad's voice or another Piper voice."""
    import wave

    piper_voice = _load_piper(voice_name) if voice_name else load_voice()
    with wave.open(str(path), "wb") as f:
        piper_voice.synthesize_wav(text, f, syn_config=synthesis_config())


EDGE_RATE_HZ = 22050  # sample rate Chad plays Edge's voice at


def sample_rate() -> int:
    if TTS_ENGINE == "edge":
        return EDGE_RATE_HZ  # no need to load Piper just to know this
    try:
        return load_voice().config.sample_rate
    except Exception:
        return 22050  # espeak's rate, used if Piper can't load


def warm_up() -> None:
    """Get the voice ready at startup so the first answer isn't extra slow."""
    if TTS_ENGINE == "edge":
        try:
            import edge_tts  # noqa: F401  (takes ~2s on a Pi 3, so do it now)
        except Exception as error:
            print(f"(edge-tts isn't installed, using Piper: {error})")
            load_voice()
        return
    load_voice()


def make_audio(text: str, rate: int) -> bytes:
    """Turn one sentence into raw 16-bit mono audio at `rate` samples a second."""
    if TTS_ENGINE == "edge":
        try:
            return _apply_effect(_edge(text, rate), rate)
        except Exception as error:
            print(f"(Edge voice failed, using Piper: {error})")
    try:
        config = synthesis_config()
        piper_voice = load_voice()
        audio = b"".join(
            chunk.audio_int16_bytes for chunk in piper_voice.synthesize(text, config)
        )
        if piper_voice.config.sample_rate != rate:
            audio = _resample(audio, piper_voice.config.sample_rate, rate)
    except Exception as error:
        print(f"(Piper voice failed, using espeak: {error})")
        audio = _espeak(text, rate)
    return _apply_effect(audio, rate)


_edge_loop = None
_edge_connector = None
_edge_lock = threading.Lock()


def _edge(text: str, rate: int) -> bytes:
    """Fetch the sentence from Edge's online voice and decode it to raw audio."""
    global _edge_loop
    with _edge_lock:
        if _edge_loop is None:
            # One background event loop for all Edge requests, so its
            # connection settings and address lookups are reused.
            _edge_loop = asyncio.new_event_loop()
            threading.Thread(target=_edge_loop.run_forever, daemon=True).start()
    start = time.monotonic()
    mp3, first_audio = asyncio.run_coroutine_threadsafe(
        _edge_fetch(text), _edge_loop
    ).result(timeout=25)
    fetched = time.monotonic()
    if not mp3:
        raise RuntimeError("no audio came back")
    # ffmpeg turns the MP3 into plain audio samples (sudo apt install ffmpeg).
    audio = subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "mp3", "-i", "pipe:0",
         "-f", "s16le", "-ac", "1", "-ar", str(rate), "pipe:1"],
        input=mp3, capture_output=True, check=True, timeout=10,
    ).stdout
    print(f"  (Edge: first sound after {first_audio - start:.1f}s, "
          f"all of it after {fetched - start:.1f}s, "
          f"decoding {time.monotonic() - fetched:.1f}s)")
    return audio


async def _edge_fetch(text: str):
    global _edge_connector
    import aiohttp
    import edge_tts

    if _edge_connector is None or _edge_connector.closed:
        # IPv4 only, and remember the server's address for 5 minutes.
        _edge_connector = aiohttp.TCPConnector(
            family=socket.AF_INET, ttl_dns_cache=300
        )
    mp3 = bytearray()
    first_audio = None
    async for chunk in edge_tts.Communicate(
        text, EDGE_VOICE, rate=EDGE_RATE, connector=_edge_connector,
        connect_timeout=5, receive_timeout=10,
    ).stream():
        if chunk["type"] == "audio":
            first_audio = first_audio or time.monotonic()
            mp3 += chunk["data"]
    return bytes(mp3), first_audio or time.monotonic()


def _resample(audio: bytes, from_rate: int, to_rate: int) -> bytes:
    return subprocess.run(
        ["sox", *_sox_raw(from_rate), "-", *_sox_raw(to_rate), "-"],
        input=audio, capture_output=True, check=True,
    ).stdout


def _sox_raw(rate: int) -> list[str]:
    """sox's way of saying 'raw 16-bit mono audio at this rate'."""
    return ["-t", "raw", "-r", str(rate), "-e", "signed", "-b", "16", "-c", "1"]


def _apply_effect(audio: bytes, rate: int) -> bytes:
    effect = EFFECT_PRESETS.get(VOICE_EFFECT, VOICE_EFFECT)
    if not effect or not audio:
        return audio
    try:
        # "gain -n -1" evens out the volume after the effects (stops clipping).
        result = subprocess.run(
            ["sox", *_sox_raw(rate), "-", *_sox_raw(rate), "-",
             *effect.split(), "gain", "-n", "-1"],
            input=audio, capture_output=True,
        )
        if result.returncode == 0:
            return result.stdout
        problem = result.stderr.decode(errors="replace").strip()
    except FileNotFoundError:
        problem = "sox isn't installed (sudo apt install sox)"
    print(f"(Voice effect skipped: {problem})")
    return audio


def _espeak(text: str, rate: int) -> bytes:
    # Free, offline, robotic backup voice: sudo apt install espeak-ng sox
    wav = subprocess.run(
        ["espeak-ng", "-s", "150", "--stdout", text], capture_output=True, check=True
    ).stdout
    return subprocess.run(
        ["sox", "-t", "wav", "-", *_sox_raw(rate), "-"],
        input=wav, capture_output=True, check=True,
    ).stdout


class Talker:
    """Speaks sentences as they come in. Makes audio and plays it at the same time."""

    def __init__(self, card: int):
        self.rate = sample_rate()
        self.texts = queue.Queue()   # sentences waiting to be turned into audio
        self.sounds = queue.Queue()  # audio waiting to be played
        # One aplay for the whole reply, fed raw audio through a pipe.
        self.player = subprocess.Popen(
            ["aplay", "-q", "-D", f"plughw:{card},0",
             "-t", "raw", "-f", "S16_LE", "-r", str(self.rate), "-c", "1"],
            stdin=subprocess.PIPE,
            stderr=subprocess.DEVNULL,  # hide harmless "underrun" notes between sentences
        )
        self.started_at = None  # time.monotonic() when he starts talking
        self._threads = [
            threading.Thread(target=self._make_loop, daemon=True),
            threading.Thread(target=self._play_loop, daemon=True),
        ]
        for thread in self._threads:
            thread.start()

    def say(self, sentence: str) -> None:
        if sentence.strip():
            self.texts.put(sentence.strip())

    def finish(self) -> None:
        """No more sentences: wait until everything has been said."""
        self.texts.put(_DONE)
        for thread in self._threads:
            thread.join()
        self.player.wait()

    def _make_one(self, text: str) -> bytes:
        try:
            start = time.monotonic()
            audio = make_audio(text, self.rate)
            took = time.monotonic() - start
            print(f"  (made {len(audio) / 2 / self.rate:.1f}s of speech "
                  f"in {took:.1f}s)")
            # A pause after a full sentence. None after a comma piece: it
            # carries straight on.
            pause = bytes(int(self.rate * PAUSE) * 2) if text[-1:] in ".!?" else b""
            return audio + pause
        except Exception as error:
            print(f"(Couldn't say {text!r}: {error})")
            return b""

    def _make_loop(self) -> None:
        # Edge's voice is made on Microsoft's computers, so several sentences
        # can be fetched at once while the first one plays. Piper runs on the
        # Pi's own processor, so it makes one at a time.
        workers = EDGE_PARALLEL if TTS_ENGINE == "edge" else 1
        with ThreadPoolExecutor(max_workers=workers) as pool:
            while (text := self.texts.get()) is not _DONE:
                self.sounds.put(pool.submit(self._make_one, text))  # kept in order
        self.sounds.put(_DONE)

    def _play_loop(self) -> None:
        while (job := self.sounds.get()) is not _DONE:
            audio = job.result()
            if not audio:
                continue
            if self.started_at is None:
                self.started_at = time.monotonic()
            try:
                self.player.stdin.write(audio)
                self.player.stdin.flush()
            except BrokenPipeError:
                print("(Speaker stopped playing. Unplugged?)")
                break
        try:
            self.player.stdin.close()
        except BrokenPipeError:
            pass


# A sentence ends with . ! or ? followed by a space (so "3.5" isn't split).
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
# Only the FIRST sentence of a reply may be split at a comma, so he can start
# talking sooner. After that he speaks whole sentences, so if the Pi ever
# needs a moment to catch up, the pause lands between sentences where it
# sounds natural, not in the middle of one. Both halves of the split must be
# at least MIN_PIECE letters, so a short tail like "..., Shawn." stays attached.
MIN_PIECE = int(os.getenv("MIN_PIECE", "40"))
_COMMA = re.compile(r"(?<=[,;:])\s+")


def _split_first(sentence: str) -> list[str]:
    """Split a long first sentence once, at the comma nearest its middle."""
    if TTS_ENGINE == "edge":
        return [sentence]  # Edge is quick, so keep the sentence whole and natural
    best = None
    for match in _COMMA.finditer(sentence):
        head, tail = sentence[: match.start()], sentence[match.end():]
        if len(head) >= MIN_PIECE and len(tail) >= MIN_PIECE:
            balance = abs(len(head) - len(tail))
            if best is None or balance < best[0]:
                best = (balance, head, tail)
    return [best[1], best[2]] if best else [sentence]


def sentences(pieces):
    """Turn a stream of text into speakable chunks, as soon as each is complete."""
    buffer = ""
    first = True
    for piece in pieces:
        buffer += piece
        *done, buffer = _SENTENCE_END.split(buffer)
        for sentence in done:
            if sentence.strip():
                yield from (_split_first(sentence) if first else [sentence])
                first = False
    if buffer.strip():
        yield from (_split_first(buffer) if first else [buffer])
