"""Public Windows media/location APIs and small weather/hardware/calendar providers."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import subprocess
import time
import urllib.parse
import urllib.request
import uuid

from nova.config import PROJECT_ROOT
from nova.ui.models import MediaItem, Hardware, Weather, CalendarItem
from nova.utils.state import atomic_json


def _app_name(aumid):
    value = aumid.split("!")[0].split("\\")[-1].removesuffix(".exe")
    lower = value.lower()
    for key, label in (("brave", "Brave"), ("spotify", "Spotify"), ("chrome", "Chrome"),
                       ("msedge", "Edge"), ("firefox", "Firefox"), ("vlc", "VLC"),
                       ("youtube", "YouTube Music"), ("music", "Music")):
        if key in lower:
            return label
    return value.split("_")[0].removeprefix("Microsoft.") or "Media player"


class MediaProvider:
    def __init__(self):
        self.manager = None
        self.handles = {}
        self.selected = ""
        self._artwork = {}

    async def refresh(self):
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager
        if self.manager is None:
            async with asyncio.timeout(5):
                self.manager = await GlobalSystemMediaTransportControlsSessionManager.request_async()
        current = self.manager.get_current_session()
        live, items = {}, []
        for session in self.manager.get_sessions():
            token = next((key for key, old in self.handles.items() if old == session), None) or uuid.uuid4().hex
            live[token] = session
            try:
                async with asyncio.timeout(3):
                    properties = await session.try_get_media_properties_async()
                playback = session.get_playback_info()
                controls = playback.controls
                timeline = session.get_timeline_properties()
                title, artist = properties.title or "Untitled", properties.artist or properties.album_artist or ""
                key = (token, title, artist)
                artwork = self._artwork.get(key)
                if artwork is None:
                    artwork = await self._thumbnail(properties.thumbnail)
                    self._artwork = {k: v for k, v in self._artwork.items() if k[0] != token}
                    self._artwork[key] = artwork
                items.append(MediaItem(token, _app_name(session.source_app_user_model_id), title, artist,
                    int(playback.playback_status) == 4,
                    max(0, (timeline.position - timeline.start_time).total_seconds()),
                    max(0, (timeline.end_time - timeline.start_time).total_seconds()), time.monotonic(), artwork,
                    bool(controls.is_play_pause_toggle_enabled or controls.is_play_enabled or controls.is_pause_enabled),
                    bool(controls.is_previous_enabled), bool(controls.is_next_enabled)))
                if self.selected not in self.handles and session == current:
                    self.selected = token
            except Exception:
                continue  # one stale/closing player must not hide the others
        self.handles = live
        valid = {item.id for item in items}
        if self.selected not in valid:
            self.selected = next((item.id for item in items if item.playing), items[0].id if items else "")
        self._artwork = {key: value for key, value in self._artwork.items() if key[0] in valid}
        return tuple(items), self.selected

    async def _thumbnail(self, reference):
        if reference is None:
            return b""
        stream = reader = None
        try:
            from winrt.windows.storage.streams import DataReader
            async with asyncio.timeout(2):
                stream = await reference.open_read_async()
                size = min(int(stream.size), 1_000_000)
                reader = DataReader(stream.get_input_stream_at(0))
                loaded = await reader.load_async(size)
                data = bytearray(loaded)
                reader.read_bytes(data)
                return bytes(data)
        except Exception:
            return b""
        finally:
            for resource in (reader, stream):
                if resource is not None:
                    try:
                        resource.close()
                    except Exception:
                        pass

    async def command(self, action, target=None):
        session = self.handles.get(target or self.selected)
        if session is None:
            return False
        async with asyncio.timeout(4):
            if action == "play_pause":
                playback = session.get_playback_info()
                controls = playback.controls
                playing = int(playback.playback_status) == 4
                # Browser/Electron sessions can expose play and pause without a
                # working toggle handler. Use the explicit action for their state.
                explicit = "try_pause_async" if playing else "try_play_async"
                enabled = controls.is_pause_enabled if playing else controls.is_play_enabled
                if enabled and hasattr(session, explicit):
                    if bool(await getattr(session, explicit)()):
                        return True
                if controls.is_play_pause_toggle_enabled:
                    return bool(await session.try_toggle_play_pause_async())
                return False
            names = {"next": "try_skip_next_async", "previous": "try_skip_previous_async", "stop": "try_stop_async"}
            if action not in names:
                return False
            return bool(await getattr(session, names[action])())


class HardwareProvider:
    def __init__(self):
        self._network = None
        self._disk_io = None
        self._sampled = time.monotonic()
        self._gpu = {}
        self._gpu_at = 0

    def refresh(self):
        import psutil
        now = time.monotonic()
        memory = psutil.virtual_memory()
        counters = psutil.net_io_counters()
        try:
            disk_io = psutil.disk_io_counters()
        except (OSError, RuntimeError):
            disk_io = None
        upload = download = 0
        disk_read = disk_write = 0
        elapsed = max(.1, now - self._sampled)
        if self._network:
            upload = max(0, counters.bytes_sent - self._network.bytes_sent) / elapsed
            download = max(0, counters.bytes_recv - self._network.bytes_recv) / elapsed
        if disk_io and self._disk_io:
            disk_read = max(0, disk_io.read_bytes - self._disk_io.read_bytes) / elapsed
            disk_write = max(0, disk_io.write_bytes - self._disk_io.write_bytes) / elapsed
        self._disk_io = disk_io
        self._network, self._sampled = counters, now
        if now - self._gpu_at > 4:
            self._gpu_at = now
            try:
                result = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu",
                    "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                values = [float(value.strip()) for value in result.stdout.splitlines()[0].split(",")]
                self._gpu = dict(gpu=values[0], vram_used=values[1] / 1024,
                                 vram_total=values[2] / 1024, gpu_temp=values[3])
            except Exception:
                self._gpu = {}
        cpu_temp = None
        try:
            sensors = psutil.sensors_temperatures()
            readings = [item.current for group in sensors.values() for item in group if item.current is not None]
            cpu_temp = max(readings) if readings else None
        except (AttributeError, OSError):
            pass
        drive = Path(os.environ.get("SystemRoot", str(PROJECT_ROOT))).anchor
        try:
            disk = psutil.disk_usage(drive or str(PROJECT_ROOT)).percent
        except OSError:
            disk = 0
        return Hardware(cpu=psutil.cpu_percent(), ram=memory.percent, ram_used=memory.used / 1024**3,
                        ram_total=memory.total / 1024**3, cpu_temp=cpu_temp, disk=disk,
                        disk_read=disk_read, disk_write=disk_write,
                        upload=upload, download=download, uptime=time.time() - psutil.boot_time(), **self._gpu)


class WeatherProvider:
    async def refresh(self, city=""):
        if city:
            location, latitude, longitude = await asyncio.to_thread(self._city, city)
        else:
            from winrt.windows.devices.geolocation import Geolocator, PositionAccuracy
            locator = Geolocator()
            locator.desired_accuracy = PositionAccuracy.DEFAULT
            locator.desired_accuracy_in_meters = 5000
            async with asyncio.timeout(10):
                position = await locator.get_geoposition_async(timedelta(minutes=5), timedelta(seconds=8))
            point = position.coordinate.point.position
            latitude, longitude = round(point.latitude, 2), round(point.longitude, 2)
            location = "Your location"
        return await asyncio.to_thread(self._forecast, location, latitude, longitude)

    @staticmethod
    def _json(url):
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "NovaDesktop/1.0"}), timeout=8) as response:
            return json.load(response)

    def _city(self, city):
        query = urllib.parse.urlencode({"name": city, "count": 1, "language": "en", "format": "json"})
        results = self._json("https://geocoding-api.open-meteo.com/v1/search?" + query).get("results", [])
        if not results:
            raise ValueError("City not found")
        item = results[0]
        return item["name"], item["latitude"], item["longitude"]

    def _forecast(self, location, latitude, longitude):
        query = urllib.parse.urlencode({"latitude": latitude, "longitude": longitude,
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
            "daily": "temperature_2m_max,temperature_2m_min", "forecast_days": 1, "timezone": "auto"})
        data = self._json("https://api.open-meteo.com/v1/forecast?" + query)
        current, daily = data["current"], data["daily"]
        return Weather(True, location, current["temperature_2m"], current["apparent_temperature"],
            current["relative_humidity_2m"], current["wind_speed_10m"], current["weather_code"],
            daily["temperature_2m_max"][0], daily["temperature_2m_min"][0], time.time(), "")


class CalendarProvider:
    def __init__(self):
        self.path = PROJECT_ROOT / "data" / "island-calendar.json"

    def refresh(self):
        events = []
        try:
            for item in json.loads(self.path.read_text(encoding="utf-8")):
                events.append(CalendarItem(datetime.fromisoformat(item["when"]), item["title"]))
        except (OSError, ValueError, KeyError, TypeError):
            pass
        from nova.utils.proactive import pending_reminders
        now = datetime.now()
        for reminder in pending_reminders():
            try:
                when = datetime.fromtimestamp(reminder["due"]) if "due" in reminder else datetime.combine(now.date(), datetime.strptime(reminder["daily"], "%H:%M").time())
                if when < now and "daily" in reminder:
                    when += timedelta(days=1)
                events.append(CalendarItem(when, reminder.get("text") or "Reminder", "Reminder"))
            except (KeyError, ValueError, TypeError, OSError):
                pass
        return tuple(sorted(events, key=lambda item: item.when))

    def add(self, when, title):
        title = title.strip()
        if not title:
            return
        try:
            existing = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            existing = []
        existing.append({"when": when.isoformat(), "title": title})
        atomic_json(self.path, existing)
