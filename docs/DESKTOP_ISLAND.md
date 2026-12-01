# Nova desktop island

Launch `run_nova.bat` for the small circular sphere at the top center of your screen. The launcher uses the existing virtual environment and runs without a console window. Nova's voice engine runs on a separate thread, so listening, model loading, and streaming replies do not block the interface.

- Hover to expand; move away to collapse. Click the sphere to keep the panel open.
- Scroll down over the island to cycle through Music, Calendar, Weather, and Hardware. Scroll up to go back, or click the bottom navigation icons.
- The sphere moves with the amplitude of Nova's actual Piper audio. Barge-in clears the speaking state when playback stops.
- Right-click for location settings, hiding, and quitting. The system tray icon can show the island again. Quit waits for the voice loop to finish and preserves Nova's normal memory checkpoint.

## Music

The source selector lists media sessions supplied by Windows. Select Brave, YouTube Music, Spotify, or another available player, then use previous, play/pause, and next. Nova's voice media commands also target the selected source. Selecting a source changes the control target; it does not start playback or pause the other players.

Windows can only expose players that publish a system media session. Disabled controls mean the player does not advertise support. Closing a player removes its session. Song titles, artwork, timing, and available controls come from the player; missing metadata stays blank rather than being invented.

## Calendar

The calendar combines Nova's reminders with local events. Select a day and use the add button to save an event. Month arrows navigate the calendar. Local events are stored in `data/island-calendar.json`; this is not an Outlook or Google Calendar connection. Local events appear in the calendar; spoken alerts still use Nova's reminder commands.

## Weather that travels with you

Device location is the default. Nova asks Windows for location access, samples a coarse location, and refreshes the forecast every ten minutes. Location coordinates are rounded before being sent to Open-Meteo for weather. Coordinates are not stored in the island settings.

If Windows cannot supply location, open Weather and click its location button, or right-click the island and choose **Use device location**. Answer any Windows permission prompt yourself. Nova does not change Windows privacy settings. Location services must be enabled for the device and desktop apps. Weather also needs an internet connection.

**Choose weather city** is an optional fallback. A chosen city persists in `data/island-settings.json`; choosing device location clears that override. The forecast includes Celsius temperature, feels-like temperature, humidity, wind in km/h, and daily high/low. Weather data: [Open-Meteo](https://open-meteo.com/).

## Hardware and troubleshooting

Hardware shows CPU, RAM, GPU, VRAM, GPU temperature, disk space and read/write rates, and separate network upload/download rates. NVIDIA statistics use `nvidia-smi`; unavailable sensors appear as unavailable. No CPU temperature is invented when Windows does not expose a sensor.

- Console mode: `run_nova.bat --no-overlay`, or set `ISLAND_ENABLED=0` in `.env`.
- Startup check without microphone/UI: `run_nova.bat --check`.
- Read-only media/hardware API check: `.venv\Scripts\python.exe -m scripts.diagnostics.island_check`. This does not start playback or request location access.
- Console output for windowless launches: `logs/nova-console.log`.
- Install UI requirements in the virtual environment with `pip install -r requirements.txt` if needed.
- Offscreen fixture preview: `.venv\Scripts\python.exe -m nova.ui.island --preview artifacts/island/music.png --page 0`. Pages 0–3 use clearly isolated sample data for layout inspection; runtime panels use live providers.
