# Troubleshooting and development notes

## Troubleshooting & hard-won fixes

A full log of the real issues we hit bringing Nova up on **Windows 11 + Python 3.14**
(bleeding-edge), and exactly how each was solved. Most come from very new package versions
that dropped old APIs, or from Linux-only assumptions in upstream tooling.

### Environment / PATH
- **`python` opens the Microsoft Store instead of running** — the Store *App execution alias*
  shadows the real interpreter. Fix: Settings → Apps → Advanced app settings → App execution
  aliases → turn off `python.exe`/`python3.exe`, or call Python by its full path.
- **`python`/`ollama` "not recognized" in a terminal** — the shell captured `PATH` before the
  install. Fix: open a fresh terminal (or refresh `PATH` from the registry).

### GPU speech-to-text (faster-whisper)
- **Only the last word is transcribed (for example "too" instead of "change to preset two")** —
  the old recorder discarded audio before a fixed RMS threshold and ended after 450 ms of silence.
  The recorder now retains 600 ms of pre-roll, uses a default RMS threshold of 0.008, and allows
  an 800 ms pause. These capture changes address possible clipping; a real microphone retest
  is still needed to assess a particular voice and room. Whisper now uses a beam size of 5
  and vocabulary hints. Override `MIC_SPEECH_THRESHOLD`, `MIC_PREROLL_MS`, `UTTERANCE_SILENCE_MS`,
  or `WHISPER_BEAM_SIZE` in `.env` as needed.
- **`RuntimeError: Library cublas64_12.dll is not found or cannot be loaded`** — ctranslate2
  needs the CUDA 12 runtime. Fix: `pip install nvidia-cublas-cu12 nvidia-cudnn-cu12`;
  `nova/stt/whisper_stt.py` adds their `bin` folders to the DLL search path via
  `os.add_dll_directory()` **before** importing `faster_whisper`. **Crucial gotcha:** keep the
  handles `os.add_dll_directory()` returns **alive** (store them in a module global) — if they're
  garbage-collected, the directory is *removed* from the search path, and ctranslate2 loads
  cuBLAS **lazily at `encode()`** (the first real transcription), long after import, so it fails
  *then*, not at startup. (Also add the dirs to `PATH` so dependent DLLs resolve.) **Testing
  gotcha:** transcribing silence skips `encode()` (the VAD filters it), so a "whisper works" test
  on silence is a false pass — validate with `vad_filter=False` on real/energetic audio. No
  NVIDIA GPU? Set `WHISPER_DEVICE=cpu`, `WHISPER_COMPUTE_TYPE=int8`.

### Text-to-speech (Piper)
- **`PiperVoice` has no attribute `synthesize_stream_raw`** — the API changed in piper-tts ≥1.3.
  Fix: use `voice.synthesize(text)` and iterate the yielded `AudioChunk` objects
  (`.audio_int16_array`, `.sample_rate`). See `nova/tts/piper_tts.py`.
- **Voice download is truncated / `INVALID_PROTOBUF: Protobuf parsing failed`** —
  `Invoke-WebRequest` cut the Git-LFS file short. Fix: download via `huggingface_hub`
  (handles LFS + integrity), not a raw HTTP GET.

### Brain (Ollama / qwen3)
- **A timeout claims Ollama is offline or a model is missing** — the old client stopped reading
  after 15 seconds and classified timeouts as connection failures. Local requests now allow
  180 seconds for a cold model load, with separate timeout, missing-model, and connection messages.
  `switch to 14B`, `switch to fourteen B`, `fourteen bee`, and `change the model to 14B` route
  directly without asking the current model to call a tool. A larger read timeout does not
  repair a model runner crash or make CPU-offloaded inference faster.

### GCC lighting
- **Every preset fails with a generic privileges message** — the old encoded command embedded
  the whole adapter, exceeding Windows' command-line limit (`WinError 206`). Nova now encodes
  only a short loader and records the actual error and stage in `data/lighting-last-result.json`.
- **GCC runs elevated** — the adapter checks the actual token elevation of both processes.
  The installed bridge runs three fixed, administrator-owned tasks without per-command UAC.
  Run `scripts/automation/install_lighting_bridge.py` once to install/update its protected copy
  of the adapter. Only the fixed white/aorus/off task actions are exposed to normal Nova processes.
  An elevated Nova session can also control GCC directly. Without either path, Nova requests
  UAC for a separate temporary RGB helper. Set `GCC_ALLOW_ELEVATION=0` to disable that fallback. The helper selects
  saved RGB profiles only, verifies GCC's active selection, and minimizes GCC after success.
  If selection fails, it restores the previous window state.
  The fallback script and result are staged on the local temporary drive, since elevated tokens
  may not see the project's mapped drive. The persistent bridge uses local protected paths.
- **"Preset" is treated as a model** — incomplete requests such as `change to preset` now ask
  which lighting preset; `to preset 5` executes directly. Restart Nova after Python source updates
  so an older process cannot keep using the previous command matcher.

### Startup elevation and PC power
- Normal startup requests administrator access once. `--check` bypasses it, and `--no-admin`
  or `NOVA_START_AS_ADMIN=0` opts out. It does not disable UAC or save an administrator password.
- `set the computer to sleep` now routes directly rather than relying on model narration.
  The native sleep path enables `SeShutdownPrivilege`, calls `SetSuspendState(False, False, False)`,
  and checks the return value. [Microsoft's sleep API requirements](https://learn.microsoft.com/en-us/windows/win32/api/powrprof/nf-powrprof-setsuspendstate).
- Shutdown/restart require the separate four-digit code, then wait 60 seconds unless explicitly
  requested `now`. A visible cancel button and `cancel shutdown` stop the confirmation/countdown.
  The timer is owned by Nova: [Windows' positive shutdown timeout implies forced app closure](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/shutdown),
  so the final command uses `/t 0` without `/f`. Native failures are reported in the island/voice
  loop and `data/power-action.json`; the assistant never reports an unexecuted action as complete.

### Other Ollama notes
- **Nova reads its reasoning aloud** — qwen3 emits `<think>…</think>`. Fix: hide those blocks
  before speaking. With streaming, a tag can arrive split across chunks (`<thi` + `nk>`), so
  `SentenceStream` in `nova/brain/gpt_llm.py` holds back a possible partial tag instead of regex-ing
  the finished text.
- **Replies take ~20 s** — it's *not* your CPU or network (everything's local). Two causes:
  (1) qwen3 *thinks* (chain-of-thought) before every answer, even after we hide it — pure
  latency. Fix: no thinking for plain chat, thinking only for command-like requests
  (`THINK_FOR_COMMANDS`), and everyday commands skip the LLM entirely (`FAST_COMMANDS`).
  **Gotcha:** qwen3's `/no_think` soft switch (text appended to the message) is silently
  **ignored by current Ollama** — 0.30.9 still streamed ~1,000 characters of hidden reasoning per
  chat reply with it. `think: false` in the OpenAI-compatible request is ignored too. What works
  is the request option **`reasoning_effort: "none"`** (sent via `extra_body`): hidden reasoning
  dropped to zero. Together with the `127.0.0.1` fix below, chat's first sentence now arrives in
  ~0.3 s (was ~3.6 s), and a command that calls a tool dropped from ~8 s to ~4 s.
  (2) The **first** reply after startup loads the 5 GB model into VRAM (~10 s, one-time);
  later turns are warm (~2 s plain, ~4 s with a tool call). **Gaming at the same time** is the
  other big factor — the game and the LLM fight over the same VRAM/GPU, and if VRAM is full
  Ollama spills layers to the CPU (much slower). For snappy replies, don't game simultaneously,
  or `switch to` a smaller model while gaming.
- **Conversation gets forgetful in a long chat** — Ollama gives the model a **4,096-token**
  context by default, and Nova's system prompt + 19 tool schemas already use ~1,900 of it, so a
  long conversation starts dropping its oldest turns. **Gotcha:** the OpenAI-compatible endpoint
  **ignores `num_ctx`** — sent as `options.num_ctx` or as a bare `num_ctx`, the loaded context
  stayed 4096 (check with `ollama ps`). Only two things work: set `OLLAMA_CONTEXT_LENGTH` for the
  Ollama server (affects everything it serves), or `ollama create` a derived model with
  `PARAMETER num_ctx 8192` (no extra disk, reuses the same blobs) and point Nova at that tag.
- **A big MoE model crashes on load: `CUDA error: shared object initialization failed`** —
  Ollama 0.30.9's CUDA **flash-attention** kernel dies on qwen3.6-class MoE models (the log names
  `ggml_cuda_flash_attn_ext_mma_f16_case`, then `llama-server terminated ... 0xc0000409`). It is
  NOT an unsupported architecture — CPU-only (`"options": {"num_gpu": 0}`) runs fine. Fix: start
  the server with **`OLLAMA_FLASH_ATTENTION=0`**. Measured cost on qwen3:8b/14b: ~1% throughput
  (118 vs 119 tok/s). Nova sets it when it starts Ollama itself; the tray app needs the user env
  var. Related red herring: while the kernel was crashing, the server logged `qwen tool call
  parsing failed / XML syntax error`, which looked like a parser incompatibility but was just
  garbled output from the dying kernel — with flash attention off, tool calls parse 8/8.
- **Ollama offloads too much of an MoE and crashes** — the scheduler tried to put **41 of 42
  layers (~22 GB)** of a 22.3 GB model into 14.7 GB of free VRAM. Fix: cap it yourself. Per-request
  `options` are ignored by the OpenAI endpoint, so bake it into a derived model — a Modelfile
  with `FROM qwen3.6:35b-a3b`, `PARAMETER num_gpu 24`, `PARAMETER num_ctx 8192`, then
  `ollama create qwen3.6-nova:35b-a3b -f Modelfile`. Costs no extra disk (same blobs) and is the
  same trick that raises the 4K context.
- **Every reply has a ~2 s dead spot, even tiny ones** — on Windows, `localhost` resolves to IPv6
  `::1` first, but Ollama only listens on IPv4 `127.0.0.1`, so every request sat through a ~2 s
  failed IPv6 attempt before falling back (measured: 2.06 s via `localhost` vs 0.001 s via
  `127.0.0.1`). Ollama's own timings showed each reply needed only ~0.6 s of real work; the rest
  was this. A command that uses a tool makes two requests, so it paid twice. Fix:
  `OLLAMA_BASE_URL=http://127.0.0.1:11434/v1` (now the default in `config.py`).
- **Nova uses emoji** even though the prompt says not to — models leak them anyway. Fix: a hard
  emoji/pictograph (and markdown `*`/`#`) strip on every spoken sentence (`_speakable` +
  `_EMOJI_RE` in `gpt_llm.py`), plus a firmer prompt rule.
- **She says "opening Steam" but nothing opens** — two separate bugs. (1) The launcher only knew
  exes on `PATH`, so installed apps like Steam/Discord/YouTube Music never resolved; fixed by
  resolving Start Menu shortcuts (`nova/skills/apps.py`). (2) qwen3 often *narrates* a tool action
  without calling the tool (worse with `/no_think`). Fixes: a "NEVER FAKE AN ACTION" prompt rule,
  thinking for command-like requests, and **instant commands** (`nova/brain/fastpath.py`), which run
  everyday commands directly so the model never gets the chance to fake them.
- **Wrong / made-up time or date** (e.g. "11:32 AM on Sunday, June 14" when it's really late
  June) — qwen3 **didn't call the `get_current_time` tool**, it *hallucinated* a time. Worse,
  that wrong answer got saved to `data/memory.json`, so it parroted the same lie on every later
  turn (**memory poisoning**). Fixes: (1) a `CRITICAL:` prompt rule forcing a tool call for any
  time/date question and `temperature=0.3` for obedience; (2) clear the poisoned history
  (`del data/memory.json` — it rebuilds empty). The clock and tool were always correct; the
  model just wasn't using them.
- **Every reply errors with "model not found"** — `LOCAL_LLM_MODEL` points at a model you
  haven't pulled. Fix: `ollama pull <model>` or change `.env`.

### Voice & interaction (robotic voice, barge-in, exit words)
- **Voice sounds robotic** — that's the Piper voice model, not a bug. The original `amy-medium` was
  replaced by **`en_US-libritts_r-medium`** (LibriTTS-R, the most human-like; now the default).
  Another good option is `en_US-hfc_female-medium`. Download the `.onnx` + `.onnx.json` from
  [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices) into `models/piper/` (use
  `huggingface_hub`, not a plain fetch — a raw download truncates the model → `INVALID_PROTOBUF`)
  and point `PIPER_MODEL_PATH` at it in `.env`.
- **Long silence before she says anything** — the old loop waited for the *whole* reply from
  qwen, then synthesized *all* of it with Piper, and only then played it. Fix: stream it. The brain
  yields each sentence as soon as it's complete; `nova/tts/speaker.py` synthesizes it in a background
  thread and plays it the moment the previous sentence ends (it asks PortAudio whether the clip is
  still playing, because a wall-clock timer clips each sentence's tail by the output latency). The
  mic is watched for the whole reply with one start-up grace period, so barge-in carries across
  sentence boundaries, and it also cancels generation (`cancel_reply`). Only the part she actually
  said is saved to memory. Memory summarization moved to a background thread so it never delays
  her voice.
- **Barge-in won't stop her when you talk over her** — the detector is a mic-energy threshold, so
  it's setup-dependent. Run once with `BARGE_DEBUG=1` to print your peak mic level each reply,
  then set `BARGE_RMS_THRESHOLD` in `.env` just under it. On speakers the mic also hears Nova's
  own voice (echo) — **headphones make barge-in reliable**. A monitor-mic that fails to open now
  prints a warning instead of silently disabling barge-in.
- **"quit" doesn't exit but "exit" does** — "quit" is a short plosive word Whisper often
  mis-hears as "with"/"it". Use **"exit", "stop", "goodbye", or "bye"** (all matched by
  `is_exit_command`, whole-utterance so "stop the music" won't quit). We deliberately DON'T map
  "with"/"it" to quit — that would cause random accidental exits.
- **Ollama server dies during a network blip; pulls crawl** — restart the Ollama app. A
  half-finished `ollama pull` leaves a `sha256-…-partial` blob in `~/.ollama/models/blobs`
  (safe to delete to reclaim space; complete blobs have no `-partial` suffix).

### Large downloads on a flaky/slow link
- **`ollama pull` never finishes on a slow, drop-prone link** — it splits the blob into 16 parallel
  parts but only writes a part's progress to disk when that whole **~580 MB part completes**. At
  ~1 MB/s shared across 16 parts, each part needs hours, so any fatal exit restarts from zero:
  measured here as **11 attempts, 0 MB of durable progress** (`ollama ps` shows nothing; the
  `blobs/*-partial-N` JSON files all stay at `"Completed":0`). The server log gives it away:
  `part 14 stalled; retrying`.
  **Fix: `python scripts/models/fetch_model.py ollama qwen3:14b`** — it downloads the weights blob from
  Ollama's own CDN with 8 parallel range requests, flushes progress every 5 s, verifies the
  sha256, and drops the blob into Ollama's store under the name Ollama expects. Then
  `ollama pull qwen3:14b` finds the big blob present and only fetches the few KB of
  template/params/manifest. Measured: **1.0-1.1 MB/s with all 8 streams live**, and a dropped
  connection costs seconds instead of hours.
- **Don't reach for Hugging Face as the workaround** — it resumes properly but routes through its
  Xet backend, which managed only **76-250 KB/s** here, and parallel range requests to it mostly
  time out (1 of 4 streams got data). `fetch_model.py hf <repo> <file>` exists for provenance
  reasons, but Ollama's CDN is ~4x faster on this connection.
- **HF feature file stalls / `httpx.ReadTimeout`** — HuggingFace's Xet backend and the default
  10s read-timeout choke on big files over a poor connection. Fixes that worked:
  `HF_HUB_DISABLE_XET=1`, `HF_HUB_DOWNLOAD_TIMEOUT=120`, and ultimately a **byte-range
  resumable downloader** (`Range: bytes=N-`, retry-resume up to hundreds of times) launched as
  a **detached** `Start-Process` — harness/agent background tasks have a lifetime cap and die
  mid-download, but a detached process survives.
- **`Start-Process` fails with `can't open file 'Z:\VS'`** — the space in `Z:\VS CODE` split the
  argument. Fix: pass a **relative** script path + `-WorkingDirectory "Z:\VS CODE\Nova"`.

### Custom "hey Nova" wake-word training — why it needs WSL/Linux
openWakeWord's training pipeline assumes Linux. On Windows + Python 3.14 we hit a *cascade* of
incompatibilities. Each was individually patched in `scripts/wakeword/train_wakeword.py`, but
they kept coming — in order:

1. **MSVC compiler required** — `audiomentations` pulls `numpy-minmax`/`numpy-rms`, which have no
   Python 3.14 wheel and build from C source. Fix: pin **`audiomentations<0.34`** (drops them).
2. **`acoustics` import fails** — does `from scipy.special import sph_harm` /
   `from scipy.interpolate import interp2d`; both **removed in scipy ≥1.17 / ≥1.14**. Fix:
   restore the names on `scipy` before openWakeWord imports `acoustics`.
3. **numpy 2.0 removed aliases** (`np.float`, `np.int`, …) used by old deps. Fix: restore them.
4. **`generate_samples` signature mismatch** — the current piper-sample-generator moved the
   function into a package and now **requires a `model` arg** the (older) trainer never passes.
   Fix: a tiny `generate_samples.py` adapter shim that injects the `.pt` model path.
5. **`ImportError: TorchCodec is required` (via `torchaudio.load`)** — torchaudio ≥2.9 routes
   audio loading through TorchCodec (not installed; needs FFmpeg). Fix: monkeypatch
   `torchaudio.load` to fall back to **soundfile** (already installed).
6. **`module 'torchaudio' has no attribute 'info'`** — same removal. Fix: soundfile `info` shim.
7. **`ValueError: Clip does not have the correct sample rate!`** — piper clips are 22.05 kHz and
   ESC-50 noise is 44.1 kHz, but openWakeWord is **strict 16 kHz**. Fix: resample all clips +
   noise to 16 kHz (scipy `resample_poly`).
8. **`torchmetrics` ↔ `speechbrain` k2_fsa clash** — importing `openwakeword.data` (→ speechbrain)
   before `torchmetrics` triggers a lazy import of `k2_fsa`, an optional dep needing `k2`
   (uninstalled). Fix: `import torchmetrics` first.
9. **`PermissionError: [WinError 32]` in `trim_mmap`** — openWakeWord `os.remove`s a feature file
   that is **still memory-mapped** (`utils.py` keeps the `open_memmap` handle open across the
   trim). Deleting an mmap'd file is legal on Linux, **forbidden on Windows**, and the lock is
   held inside the library where we can't reach it. **Not fixable from outside.**
10. **Next would be** `DataLoader(num_workers>0)` pickling a generator-backed `IterableDataset`,
    which fails on Windows (spawn) but works on Linux (fork).

**Conclusion:** issues 9–10 are fundamental Linux assumptions (delete-while-mmapped, fork-based
multiprocessing), not one-line patches. The right fix is to **train in WSL2** (Ubuntu on
Windows). The data we already downloaded is reused from `/mnt/z/VS CODE/Nova/training/` — no
re-download. Everything *else* in Nova runs natively on Windows; only the custom wake word
needs Linux, and `hey_jarvis` works in the meantime.

### Power outage mid-training
The training ran as a detached process and died with the outage, but **all downloaded data and
generated clips survived on disk** — so recovery was just relaunching; nothing re-downloaded or
re-generated. (The expensive steps write to disk and are inherently resumable.)

### Running the wake-word training in WSL2 (the fix that worked)
Moving to WSL2 (Ubuntu) cleared the two fatal Windows blockers — but a few new issues came up
there too:

- **WSL not installed** — `wsl --install` in an **admin** PowerShell, then **reboot**. (The
  Start-menu Ubuntu launcher may "open and close instantly"; running `wsl ...` from PowerShell
  works regardless.)
- **Privileged setup without a password** — `wsl -u root <cmd>` runs as root passwordless, so
  `apt` installs need no login.
- **Garbled output / quoting hell** — set `$env:WSL_UTF8=1` for clean text, and pass multi-line
  bash via a file: `wsl bash -c "tr -d '\r' < /mnt/c/.../script.sh | bash"` (the `tr` strips
  Windows CRLF). Inline heredocs through PowerShell→WSL→bash get mangled.
- **Ubuntu 26.04 also ships Python 3.14** — so the scipy/numpy/torchaudio API-removal issues
  *recur*, but the **same** `train_wakeword.py` shims fix them (they're cross-platform). The two
  *fatal* Windows blockers (`trim_mmap` `os.remove`, fork multiprocessing) simply don't exist on
  Linux, so training **completes**.
- **`openwakeword==0.6.0` won't install on Linux** — it hard-requires `tflite-runtime`, which has
  no Python 3.14 wheel, so pip silently falls back to **0.4.0, which has no `train` module at
  all**. Fix: `pip install --no-deps openwakeword==0.6.0` (training uses ONNX, not tflite, and the
  deps are already installed).
- **Big file over the drive mount** — numpy `mmap_mode='r'` on the 16.5 GB feature file works
  fine from `/mnt/z` (tested), so **no need to copy 16.5 GB into Linux**. Keep the *output*
  (computed features, the model) on the WSL **native** filesystem (`~/...`); only read big inputs
  from `/mnt/z`.
- **piper not installed in WSL** — the trainer still `import`s `generate_samples`, so the shim
  degrades to a stub (we reuse the already-generated 16 kHz clips, so generation is skipped).
- **Keeping the long job alive** — launch with `setsid … &` so it survives the `wsl.exe` call
  returning.

One-time setup, then run (reuses all the Windows-side data/clips):
```bash
# in WSL (Ubuntu)
sudo apt install -y python3-pip python3-venv build-essential ffmpeg libsndfile1
python3 -m venv ~/nova-train
~/nova-train/bin/pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu
~/nova-train/bin/pip install "audiomentations<0.34" torch_audiomentations speechbrain acoustics \
    torchinfo torchmetrics pronouncing mutagen soundfile
~/nova-train/bin/pip install --no-deps openwakeword==0.6.0
~/nova-train/bin/pip install onnxscript   # torch's ONNX exporter needs it
~/nova-train/bin/python -c "import openwakeword.utils as u; u.download_models()"

cd "/mnt/z/VS CODE/Nova"
NOVA_TRAIN_CONFIG=scripts/wakeword/hey_nova_wsl.yaml ~/nova-train/bin/python scripts/wakeword/train_wakeword.py
```
The result `hey_nova.onnx` goes to `models/wakeword/` on the Windows side; set `USE_WAKE_WORD=1`
and `WAKE_WORD_MODEL=models/wakeword/hey_nova.onnx` in `.env`.

### WSL training — runtime gotchas (memory, multiprocessing, export)
Even on Linux, getting the run to actually *finish* took a few more fixes — all handled in
`scripts/wakeword/train_wakeword.py` and the WSL config:

- **OOM-killed at ~75% of training.** WSL2 only gets ~half your Windows RAM (7.6 GiB here), and
  two things blew past it — both fixed:
  - openWakeWord builds a **sliding-window array** from `validation_set_features.npy`
    (`[X[i:i+16] for i in range(0, N, 1)]` over ~480k frames = a multi-GB array). Fix: **truncate
    the FP-validation set** (e.g. to 50k frames) — it only estimates a false-positive rate and
    doesn't affect the trained model.
  - mmap'ing the 16.5 GB feature file straight from `/mnt/z` (the Windows drive mount) creates
    **non-reclaimable** pages that accumulate. Fix: **copy big inputs to native ext4** (`~/...`),
    where mmap pages are evictable file-cache, and point the config there. (Raising the WSL RAM
    cap via `.wslconfig` helps too, but the array can exceed even that — shrink it.)
- **`PicklingError: Can't pickle <class '__main__.IterDataset'>` at the training step.** Python
  3.14 changed the default multiprocessing start method to `forkserver` on Linux, so
  `DataLoader(num_workers>0)` tries to pickle openWakeWord's generator-backed dataset. Fix:
  `multiprocessing.set_start_method("fork", force=True)`.
- **`OSError: ... written` / corrupt `.npy`.** `np.save` over a file that's still mmap-open
  corrupts it (partial write). Fix: write the truncated set to a **new** filename, reading from
  the intact source.
- **`ModuleNotFoundError: No module named 'onnxscript'` at the final export.** torch's ONNX
  exporter needs it. Fix: `pip install onnxscript` (now in the setup above).

Operational note: long *blocking* WSL commands launched from PowerShell get SIGTERM'd after ~30 s
in this setup, so run the training **detached** (`setsid … &`, writing to a log) and poll with
short, non-blocking checks.
