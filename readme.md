# Nova — local voice companion

Nova listens through Whisper, thinks through a local Ollama model, and speaks through Piper.
It keeps conversation memory, runs Windows skills, and can inspect the foreground screen.

## Run

Use `run_nova.bat`, or the existing virtual environment:

```powershell
.\.venv\Scripts\python.exe nova.py
.\.venv\Scripts\python.exe -m nova --check
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

`nova.py` is only a compatibility launcher. Application code is in `nova/`.
`--check` verifies configuration and skill imports without opening audio devices.
Normal startup requests Windows administrator access once, before loading audio or the model.
After approval, commands run in that elevated Nova session. `--no-admin` or
`NOVA_START_AS_ADMIN=0` opts out; `--check` never requests elevation.

For a new installation, install `requirements.txt`, install Ollama, and pull `qwen3:8b`.
Optional wake-word and alternative speech backends are in `requirements-optional.txt`.
Copy `.env.example` to `.env`; existing `.env`, downloaded models, and saved memory remain in place.
Piper needs its `.onnx` voice and matching `.onnx.json` in `models/piper/`.
See [troubleshooting and model setup](docs/TROUBLESHOOTING.md) for the full Windows/GPU notes.

## Model modes

| Voice command | Model / behavior |
| --- | --- |
| `everyday mode` / `fast mode` | `qwen3:8b`, the startup default |
| `smart mode` / `switch to 14b` / `switch to fourteen B` | `qwen3:14b` |
| `heavy mode` / `work mode` | `HEAVY_MODEL`, currently the installed `qwen3.6-nova:35b-a3b` |
| `gaming mode` | `qwen3:4b`, remembering the exact prior model |
| `done gaming` | Restore the prior model |
| `experimental mode` | `qwen3.5:2b`, once installed |
| `automatic mode` | Explicitly enable the optional VRAM ladder |

Steam game detection restores the previous model after the game has closed for about 15 seconds.
Set `GAME_PROCESS_NAMES` for non-Steam games. Automatic up-sizing is off by default.
Heavy models may load slowly or use system RAM; the existing 35B model has Ollama compatibility
notes in the troubleshooting guide. Nova reports the actual model tag when switching.

## Companion and Windows features

- **Conversation and screen context:** persistent memory plus foreground app/title context.
  Ask what is on screen to use accessibility text and the configured local `VISION_MODEL`.
  Screenshots stay in memory. Without that vision model installed, accessibility text still works.
- **Occasional observations:** `companion mode` enables them; `quiet mode` disables them.
  Observations pause during gaming and AFK. Frequency is controlled by `COMPANION_INTERVAL_S`.
- **Barge-in:** detected speech aborts the actual output stream, discards queued audio, and
  cancels generation. Interrupted audio is retained for the next transcription. Only completed
  spoken sentences are added to the assistant's conversation history. This path uses Piper;
  speakers may need threshold tuning to avoid echo triggers. Use `BARGE_DEBUG=1` when tuning.
- **Startup apps:** `launch my startup apps` opens Brave, Discord, and Steam by default,
  skipping apps already running. Change `STARTUP_APPS` to customize the list.
- **Recovery:** Nova writes app snapshots every 15 seconds and marks a session clean only
  after saving memory on exit/shutdown. After an unclean exit it offers to restore the saved
  apps. Say `resume my session` or `discard recovery`. This restores apps, not unsaved documents,
  browser tabs, or exact window positions; a dirty marker cannot prove Windows itself crashed.
- **Messages on request:** ask for a draft for the current Discord conversation, then say
  `send it`. Nova checks the same conversation and an empty focused message box before sending.
- **AFK replies:** eligibility starts after five minutes of keyboard, mouse, **and** voice
  inactivity. This is independent of Nova's five-minute voice sleep. Set `AFK_SELF_NAME` and
  `AFK_REPLY_CONTACTS` before automatic replies are enabled. The current implementation sends
  a brief message identifying Nova, only for new, verifiable messages in an allowed foreground
  Discord conversation, with a cooldown. If Discord does not expose stable message/author IDs
  through accessibility, Nova sends nothing. It does not scan all background DMs.
- **Web tasks:** search results, page reading, and downloads into `downloads/`. Downloaded
  files are never executed automatically.
- **Lighting:** `change light mode to white`, `change light mode to aorus`, or `lights off`
  select GCC presets 1, 2, and 5 (`off`). The adapter verifies saved preset names/numbers and
  targets GCC's RGB Fusion profile selector and confirms the active saved profile before
  reporting success. Presets 1 (white), 2 (aorus), and 5 (off) have been verified live.
- **Numbered lighting commands:** `switch preset to number 1`, `preset number two`, and
  `turn off the lights` also execute directly. Simply saying `preset 1`, `preset 2`, or
  `preset 5` selects white, aorus, or off. The latest GCC result and control diagnostics
  are saved in `data/lighting-last-result.json`.
- **Window controls:** `minimize brave`, `restore steam`, `close discord`, or
  `maximize task manager` / `minimize this window`. Opening an already-open app brings its
  window forward instead of launching another copy. Maximize/minimize/restore verify the
  resulting window state before reporting success. Closing requests normal window closure and preserves save prompts;
  it does not force-kill an app or guarantee that a tray app quits its background process.

GCC lighting uses GCC's own launcher to restore its tray view, selects and verifies the
requested preset, then minimizes GCC automatically. If selection fails, it restores the previous window state.
The installed RGB bridge runs three fixed tasks without per-command UAC. Its adapter and
receipts live in `C:\Program Files\Nova RGB Bridge` with administrator-owned code; normal
users can only read/run the fixed tasks. Setup or update it with
`.\.venv\Scripts\python.exe scripts/automation/install_lighting_bridge.py` (one administrator prompt).
Without the bridge, an elevated Nova session can control GCC directly; an unelevated session
can request per-command UAC as a fallback (`GCC_ALLOW_ELEVATION=0` disables that fallback).

- **Existing skills:** apps/sites, media/volume, notes, dictation, reminders, system stats,
  and confirmed PC sleep/shutdown/restart remain available.

## PC power commands

| Voice command | After the separately spoken confirmation code |
| --- | --- |
| `set the computer to sleep` | Request Windows sleep |
| `shutdown` / `shut down my computer` | Start a 60-second countdown |
| `shutdown now` | Skip the countdown |
| `restart` / `restart now` | Same countdown/now behavior as shutdown |
| `shutdown in five minutes` | Use the requested timer |
| `cancel shutdown` / `cancel` | Cancel the pending confirmation or countdown |
| `shutdown status` | Read the remaining time |

Nova gives a fresh four-digit code. Say `confirm shutdown` (or `confirm sleep`/`confirm restart`)
followed by those digits within 45 seconds. Digits can be spoken individually. The code is
a second deliberate confirmation, not independent two-factor authentication. The island shows
the code/countdown and a **Cancel power** button. Even `shutdown now` requires the code.
No power action occurs on a request alone. Quitting Nova cancels its pending countdown.

Before executing, Nova saves memory and session state. Sleep enables the required Windows
shutdown privilege and checks `SetSuspendState`'s return value. Nova owns its countdown and
uses Windows `/t 0` without `/f` at the end, preserving Windows' handling of unsaved applications.

Voice capture retains 600 ms before speech detection and waits for 800 ms of silence at the
end, preserving quiet opening words and short pauses. Whisper uses a beam size of 5 and hints
for preset/model names. Tune `MIC_SPEECH_THRESHOLD` if the microphone is unusually quiet or noisy.
Local model requests allow 180 seconds for cold loads (`OLLAMA_READ_TIMEOUT_S`); a timeout
reports a slow model separately from a connection failure. Direct model and lighting commands
remain available while an interrupted generation is waiting to finish.

## Project layout

```text
nova.py                  Compatibility launcher
nova/
  main.py                Startup and simple voice loop
  realtime.py            Wake/listen/reply loop
  config.py              Configuration and project paths
  brain/                 LLM, streaming, memory, routing, model policy
  skills/                Registered Windows and companion capabilities
  stt/                   Speech recognition backends
  tts/                   Voice synthesis and abortable playback
  wake/                  Wake-word detection
  representation/        Transcript preprocessing
  utils/                 Session recovery, AFK, desktop, logging, activity
scripts/
  models/                List, pull, fetch, benchmark, and Vosk download tools
  audio/                 Microphone/device diagnostics
  automation/            GCC RGB preset adapter
  wakeword/              Wake-word training and documentation
tests/                   Regression tests without live messages/power actions
docs/                    Roadmap and troubleshooting notes
data/                    Local state and memory (gitignored JSON/JSONL)
models/                  Downloaded speech/wake weights (gitignored)
logs/                    Diagnostics and benchmarks (gitignored)
downloads/               User-requested files (gitignored)
```

Skills register through `@skill` in `nova/skills/registry.py`; adding a module in `nova/skills/`
automatically discovers it. Python imports use the `nova.` namespace.

## Developer tools

```powershell
.\.venv\Scripts\python.exe scripts/models/list_models.py
.\.venv\Scripts\python.exe scripts/audio/test_mic.py
.\.venv\Scripts\python.exe scripts/models/bench_models.py qwen3:8b qwen3:14b
.\.venv\Scripts\python.exe scripts/models/pull_model.py qwen3.5:2b
```

Downloads run only when explicitly invoked. Model pull progress is saved to
`data/model-download.json`. The downloader reuses paused Ollama byte ranges, saves durable
progress every five seconds, retries transient connection failures without a retry limit,
and checks SHA-256 before registering the model. A paused download is not resumed by launching Nova.

See [the roadmap](docs/ROADMAP.md) for correction learning and future integrations.
