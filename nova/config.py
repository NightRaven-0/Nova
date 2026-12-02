# Loads .env + constants (backend selection, model paths, audio settings)

import os
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")


def project_path(value):
    path = Path(value).expanduser()
    return str(path if path.is_absolute() else PROJECT_ROOT / path)

# ---------------------------------------------------------------------------
# Assistant identity
# ---------------------------------------------------------------------------
ASSISTANT_NAME = "Nova"  # Natural-language Oriented Voice Assistant
NOVA_START_AS_ADMIN = str(os.getenv("NOVA_START_AS_ADMIN", "1")).lower() in {"1", "true", "yes", "on"}

# ---------------------------------------------------------------------------
# Backend selection  (the main "offline vs cloud" control)
#   STT_BACKEND : "whisper" (offline, GPU) | "vosk" (offline, light)
#   LLM_BACKEND : "ollama"  (offline, GPU) | "openai" (cloud)
#   TTS_BACKEND : "piper"   (offline)      | "elevenlabs" (cloud) | "none" (text only)
# Defaults below are FULLY OFFLINE.
# ---------------------------------------------------------------------------
STT_BACKEND = os.getenv("STT_BACKEND", "whisper").lower()
LLM_BACKEND = os.getenv("LLM_BACKEND", "ollama").lower()
TTS_BACKEND = os.getenv("TTS_BACKEND", "piper").lower()

# ---------------------------------------------------------------------------
# API keys — only required when the matching cloud backend is selected
# ---------------------------------------------------------------------------
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY")

if LLM_BACKEND == "openai" and not OPENAI_API_KEY:
    raise ValueError("LLM_BACKEND=openai but OPENAI_API_KEY is missing in .env")
if TTS_BACKEND == "elevenlabs" and not ELEVENLABS_API_KEY:
    raise ValueError("TTS_BACKEND=elevenlabs but ELEVENLABS_API_KEY is missing in .env")

# ---------------------------------------------------------------------------
# Local LLM (Ollama, OpenAI-compatible endpoint)
# ---------------------------------------------------------------------------
# 127.0.0.1, not "localhost": on Windows localhost resolves to IPv6 ::1 first, but
# Ollama listens on IPv4 only, so every request waited ~2 s for the fallback.
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434/v1")
OLLAMA_READ_TIMEOUT_S = float(os.getenv("OLLAMA_READ_TIMEOUT_S", "180"))
LOCAL_LLM_MODEL = os.getenv("LOCAL_LLM_MODEL", "qwen3:8b")
OPENAI_LLM_MODEL = os.getenv("OPENAI_LLM_MODEL", "gpt-4o-mini")

# ---------------------------------------------------------------------------
# Speech-to-text
# ---------------------------------------------------------------------------
VOSK_MODEL_PATH = project_path(os.path.join("models", "vosk-model-small-en-us-0.15"))

# faster-whisper: tiny[.en]/base[.en]/small[.en]/medium[.en]/large-v3
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "small.en")
WHISPER_DEVICE = os.getenv("WHISPER_DEVICE", "cuda")        # "cuda" | "cpu"
WHISPER_COMPUTE_TYPE = os.getenv("WHISPER_COMPUTE_TYPE", "float16")  # cpu -> "int8"

# ---------------------------------------------------------------------------
# Text-to-speech
# ---------------------------------------------------------------------------
VOICE_ID = os.getenv("ELEVENLABS_VOICE_ID", "")  # ElevenLabs voice *ID* hash, not a name
PIPER_MODEL_PATH = project_path(os.getenv(
    "PIPER_MODEL_PATH",
    os.path.join("models", "piper", "en_US-libritts_r-medium.onnx"),
))

# ---------------------------------------------------------------------------
# Audio
# ---------------------------------------------------------------------------
MIC_INDEX = os.getenv("MIC_INDEX")  # None -> system default; scripts/audio/test_mic.py lists devices
if MIC_INDEX is not None:
    MIC_INDEX = int(MIC_INDEX)
SAMPLE_RATE = 16000
CHUNK_SIZE = 4000

# ---------------------------------------------------------------------------
# Conversation memory
# ---------------------------------------------------------------------------
MEMORY_PATH = project_path(os.getenv("MEMORY_PATH", os.path.join("data", "memory.json")))
MEMORY_MAX_TURNS = int(os.getenv("MEMORY_MAX_TURNS", "20"))           # recent turns kept verbatim
MEMORY_SUMMARIZE_AFTER = int(os.getenv("MEMORY_SUMMARIZE_AFTER", "30"))  # summarize once exceeded

# ---------------------------------------------------------------------------
# Wake word + barge-in (realtime controls — used by the realtime loop)
# ---------------------------------------------------------------------------
def _env_flag(name: str, default: str = "0") -> bool:
    """Read an on/off environment variable without surprising inversions."""
    return str(os.getenv(name, default)).strip().lower() in {"1", "true", "yes", "on"}


USE_WAKE_WORD = _env_flag("USE_WAKE_WORD")
WAKE_WORD_MODEL = os.getenv("WAKE_WORD_MODEL", "hey_jarvis")
if WAKE_WORD_MODEL.endswith((".onnx", ".tflite")):
    WAKE_WORD_MODEL = project_path(WAKE_WORD_MODEL)
WAKE_WORD_THRESHOLD = float(os.getenv("WAKE_WORD_THRESHOLD", "0.2"))
WAKE_DEBUG = _env_flag("WAKE_DEBUG")  # prints live custom-model scores while sleeping
USE_BARGE_IN = str(os.getenv("USE_BARGE_IN", "1")) == "1"
# Energy (normalized RMS) the mic must exceed to count as the user talking over
# Nova. Kept high to resist the speakers' echo; lower it if using headphones.
BARGE_RMS_THRESHOLD = float(os.getenv("BARGE_RMS_THRESHOLD", "0.015"))
# Once awake (after the wake word), Nova stays in conversation and keeps listening
# WITHOUT needing the wake word again. After this many seconds of silence she goes
# back to sleep (waits for the wake word). Also the idle trigger for AFK status.
SLEEP_AFTER_S = float(os.getenv("SLEEP_AFTER_S", "300"))
# Start ready for conversation after launch, even when wake-word mode is enabled.
# After SLEEP_AFTER_S of silence Nova returns to wake-word-only listening.
START_AWAKE = _env_flag("START_AWAKE", "1")

# ---------------------------------------------------------------------------
# Proactive Nova — she speaks up on her own (reminders, long-activity nudges,
# resource alerts). A background monitor detects; the main loop delivers.
# ---------------------------------------------------------------------------
USE_PROACTIVE = str(os.getenv("USE_PROACTIVE", "1")) == "1"
PROACTIVE_ACTIVITY_HOURS = float(os.getenv("PROACTIVE_ACTIVITY_HOURS", "2"))  # nudge after this long on one app
PROACTIVE_RAM_ALERT = float(os.getenv("PROACTIVE_RAM_ALERT", "93"))           # warn above this RAM %
GREET_ON_FIRST_LAUNCH = str(os.getenv("GREET_ON_FIRST_LAUNCH", "1")) == "1"   # "good morning" once per day

# Reliability: let qwen3 think before command-like requests (open X, remind me,
# play...) so it reliably CALLS tools instead of narrating; plain chat stays fast.
THINK_FOR_COMMANDS = str(os.getenv("THINK_FOR_COMMANDS", "1")) == "1"

# Instant commands: everyday requests (open X, what time is it, pause the music,
# timers, notes) are matched and run directly with no LLM round-trip, so they're
# instant and can't be narrated-but-not-done. Anything else still goes to the LLM.
FAST_COMMANDS = str(os.getenv("FAST_COMMANDS", "1")) == "1"

# Which models actually need thinking to call tools reliably. Measured with
# scripts/models/bench_models.py on 2026-10-04 (24 command attempts each):
#   qwen3:14b  24/24 without thinking in 0.44s   (24/24 with, 2.28s)  -> no need
#   qwen3:8b   22/24 without thinking in 0.33s   (24/24 with, 1.50s)  -> worth it
# So thinking is now opt-in per model instead of for every command.
THINK_MODELS = {m.strip() for m in os.getenv("THINK_MODELS", "qwen3:8b,qwen3:4b").split(",")
                if m.strip()}

# ---------------------------------------------------------------------------
# Model ladder — run the biggest brain that fits the VRAM actually free, and
# step down when something else (a game) wants the GPU.
# Format: "tag:min_free_gb", biggest first. min_free_gb is the least free VRAM
# at which that model is worth running, NOT its file size: qwen3.6:35b-a3b is a
# mixture-of-experts model (~3B params active per token), so it stays usable
# with part of it in system RAM, while dense models want to fit entirely.
# ---------------------------------------------------------------------------
USE_MODEL_LADDER = _env_flag("USE_MODEL_LADDER", "0")
MODEL_LADDER = os.getenv(
    "MODEL_LADDER",
    # qwen3.6-nova:35b-a3b is downloaded and runs, but Ollama 0.30.9 crashes loading it
    # unreliably AND cannot parse qwen3.6 tool calls, so it is left out of the ladder
    # until Ollama is updated. Add "qwen3.6-nova:35b-a3b:13," in front to re-enable.
    "qwen3:14b:10.5,qwen3:8b:6.5,qwen3:4b:3.5",
)
MODEL_LADDER_CHECK_S = float(os.getenv("MODEL_LADDER_CHECK_S", "60"))

# Deliberate model tiers: automatic up-sizing is opt-in, never the default.
EVERYDAY_MODEL = os.getenv("EVERYDAY_MODEL", "qwen3:8b")
SMART_MODEL = os.getenv("SMART_MODEL", "qwen3:14b")
HEAVY_MODEL = os.getenv("HEAVY_MODEL", "qwen3.6-nova:35b-a3b")
GAMING_MODEL = os.getenv("GAMING_MODEL", "qwen3:4b")
EXPERIMENTAL_MODEL = os.getenv("EXPERIMENTAL_MODEL", "qwen3.5:2b")
VISION_MODEL = os.getenv("VISION_MODEL", EXPERIMENTAL_MODEL)
MODEL_KEEP_ALIVE = os.getenv("MODEL_KEEP_ALIVE", "30m")
GAME_PROCESS_NAMES = {s.strip().lower() for s in os.getenv("GAME_PROCESS_NAMES", "").split(",") if s.strip()}
SESSION_PATH = project_path(os.getenv("SESSION_PATH", os.path.join("data", "session.json")))
SESSION_SNAPSHOT_S = float(os.getenv("SESSION_SNAPSHOT_S", "15"))
STARTUP_APPS = [s.strip() for s in os.getenv("STARTUP_APPS", "brave,discord,steam").split(",") if s.strip()]
USE_SCREEN_CONTEXT = _env_flag("USE_SCREEN_CONTEXT", "1")
COMPANION_NUDGES = _env_flag("COMPANION_NUDGES", "1")
COMPANION_INTERVAL_S = float(os.getenv("COMPANION_INTERVAL_S", "600"))
BARGE_MIN_MS = int(os.getenv("BARGE_MIN_MS", "160"))
BARGE_USE_VAD = _env_flag("BARGE_USE_VAD", "1")
UTTERANCE_SILENCE_MS = int(os.getenv("UTTERANCE_SILENCE_MS", "800"))
MIC_SPEECH_THRESHOLD = float(os.getenv("MIC_SPEECH_THRESHOLD", "0.008"))
MIC_PREROLL_MS = int(os.getenv("MIC_PREROLL_MS", "600"))
WHISPER_BEAM_SIZE = int(os.getenv("WHISPER_BEAM_SIZE", "5"))
AFK_AFTER_S = float(os.getenv("AFK_AFTER_S", "300"))
AFK_REPLY_CONTACTS = {s.strip().casefold() for s in os.getenv("AFK_REPLY_CONTACTS", "").split(",") if s.strip()}
AFK_SELF_NAME = os.getenv("AFK_SELF_NAME", "").strip()
AFK_REPLY_TEXT = os.getenv("AFK_REPLY_TEXT", "Nova here, their local assistant. They're away from the keyboard and will reply when they're back.")
AFK_REPLY_COOLDOWN_S = float(os.getenv("AFK_REPLY_COOLDOWN_S", "900"))
ISLAND_ENABLED = _env_flag("ISLAND_ENABLED", "1")

# ---------------------------------------------------------------------------
# Derived / legacy flags (kept for backward compatibility)
# ---------------------------------------------------------------------------
USE_CLOUD_LLM = LLM_BACKEND == "openai"
USE_CLOUD_STT = STT_BACKEND == "openai"
USE_TTS = TTS_BACKEND != "none"
LOCAL_ONLY_MODE = str(os.getenv("LOCAL_ONLY_MODE", "0")) == "1"
