# Chad

A voice-only talking alien plush. Hold the button, talk, let go, and Chad answers out loud.

**Hardware:** Raspberry Pi 3 Model B, USB microphone, USB speaker, push button on GPIO17 (pin 11), power bank.
**Software:** Python on Raspberry Pi OS, with Google Gemini for hearing and answering, and Piper for his voice.

## How it will work (hold-to-talk)

1. Hold the button: Chad records from the mic.
2. Let go: the recording is sent to speech-to-text.
3. The text goes to a chat model (with Chad's personality).
4. The reply goes to text-to-speech and plays through the speaker.

## Setup on the Pi

```bash
sudo apt update
sudo apt install -y git python3-venv alsa-utils espeak-ng sox ffmpeg
git clone <this repo> ~/chad
cd ~/chad
python3 -m venv --system-site-packages .venv   # project Python that can still see the Pi's GPIO library
source .venv/bin/activate      # turn it on (do this each new terminal)
pip install -r requirements.txt
cp .env.example .env           # then put your Gemini API key in .env
```

## Test the audio

Find your card numbers:

```bash
arecord -l   # microphones
aplay -l     # speakers
```

The script finds the USB cards by itself. To force specific ones, set `MIC_CARD` / `SPEAKER_CARD` at the top of `scripts/audio_test.py`. Run:

```bash
python scripts/audio_test.py
```

It records 3 seconds and plays it back.

## Secrets

API keys live in `.env`, which git ignores. Never commit it. `.env.example` shows what goes in it.

## Test the button

With the button wired (red pin 1, black pin 9, white pin 11):

```bash
python scripts/button_test.py
```

Hold the button and talk, let go, and it plays your voice back. Ctrl+C quits.

## Run Chad

1. Get a free Gemini API key at https://aistudio.google.com/apikey and put it in `.env` as `GEMINI_API_KEY=...`.
2. `source .venv/bin/activate` then `python chad.py`.
3. Hold the button, ask something, let go.

Files: `chad.py` is the main loop, `brain.py` talks to Gemini (the only file to change to switch AI providers), `voice.py` makes Chad's voice, `audio.py` handles the mic and speaker.

Chad's voice comes from Piper (free, runs on the Pi). Gemini's reply streams in, and Chad starts saying the first sentence while the rest is still arriving and being turned into speech, so he starts talking much sooner. If Piper fails, Chad falls back to the `espeak-ng` robot voice.

Each answer prints its timing, like `(Gemini 1.8s, first word 3.1s, all done 9.0s)`, counted from when you let go of the button.

## Slow on a new Wi-Fi network?

Some routers take 5 seconds to answer each address lookup. Chad works around it (IPv4-only lookups that are remembered for 5 minutes, see `net.py`, plus `RES_OPTIONS=single-request-reopen` in the service). Each Edge sentence logs `(Edge: first sound after ...)`, so you can see where time goes.

## Follow-up questions

Chad remembers the last 50 back-and-forths, so you can ask follow-ups like "how tall is it?". After 15 quiet minutes he forgets and starts a fresh chat (or restart him). Change `MEMORY_TURNS` and `MEMORY_MINUTES` in `.env`. The log shows `You: ...`, which is what he heard you say.

## Chad's voice

By default Chad uses Microsoft Edge's free online voices (`edge-tts`, no key needed): set `EDGE_VOICE` and `EDGE_RATE` in `.env`. If Edge can't be reached (no internet, or the service changes), each sentence falls back to the offline Piper voice automatically. `TTS_ENGINE=piper` uses Piper only. The Piper settings below apply to the backup voice.

```bash
python scripts/voice_test.py   # hear the plain male voices and how fast the Pi makes each
```

To make his rhythm and emphasis sound more natural, compare settings by ear with `python scripts/prosody_test.py`.

Then set these in `.env` and restart Chad: `NOISE_W` / `NOISE_SCALE` (lower = steadier rhythm and tone), `PIPER_VOICE` (which voice), `SPEED` (bigger = slower, default 1.3),
`PAUSE` (quiet between sentences) and `VOICE_EFFECT` (`none` by default; `lower`, `alien`, `deep` and others add a `sox` effect).

## Speaker volume

```bash
python volume.py 60   # set to 60% (0 to 100) and save it
python volume.py      # show the current volume
```

Chad saves the level and sets it again every time he starts. You can also just ask him:
"speak louder", "turn it down", or "volume 70".

## Start Chad automatically at boot

```bash
bash scripts/install_service.sh
```

Chad then starts on every power-up, plays a startup chime and says "Chad is ready to speak" in a clear announcer voice (`ANNOUNCE_VOICE` in `.env`: any Piper voice, `chad`, or `espeak` for a robot). Hear the sounds with `python sounds.py`.
While the service is running, stop it before running `chad.py` or the test scripts by hand
(they'd fight over the mic and button): `sudo systemctl stop chad`.

- Watch the output: `journalctl -u chad -f`
- After `git pull`: `sudo systemctl restart chad`
- Or, from the Mac: double-click `update-chad.command` in this folder. It pulls, pushes your commits, then logs in to the Pi (type the Pi password if asked), pulls and restarts Chad.
- Turn auto-start off: `sudo systemctl disable --now chad`

## Goodnight (voice shutdown)

Hold the button and say "Goodnight, Chad". He says goodbye, says "Chad is shutting down", plays a shutdown chime
and powers the Pi off. Wait for the green light to stop flickering before unplugging.
(This needs Wi-Fi, since Gemini is the one listening.)
