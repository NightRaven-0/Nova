"""Background data fetching and per-player commands; never blocks the GUI/audio thread."""
import asyncio
from dataclasses import replace
import json
import threading
from nova.config import PROJECT_ROOT
from nova.ui.models import Dashboard, Weather
from nova.ui.providers import MediaProvider, HardwareProvider, WeatherProvider, CalendarProvider
from nova.utils.state import atomic_json

_active = None


def active_services():
    return _active


class IslandServices:
    def __init__(self, on_change):
        self.on_change = on_change
        self.view = Dashboard()
        self.media = MediaProvider()
        self.hardware = HardwareProvider()
        self.weather = WeatherProvider()
        self.calendar = CalendarProvider()
        self.settings_path = PROJECT_ROOT / "data" / "island-settings.json"
        try:
            self.settings = json.loads(self.settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.settings = {}
        self.city = self.settings.get("weather_city", "")
        self.permission = False
        self._weather_generation = 0
        self.loop = None
        self.thread = None
        self._closed = threading.Event()
        self._ready = threading.Event()

    def _publish(self, **changes):
        self.view = replace(self.view, **changes)
        self.on_change(self.view)

    def start(self):
        global _active
        _active = self
        self.thread = threading.Thread(target=self._run, name="nova-island-data", daemon=True)
        self.thread.start()

    def _run(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.weather_refresh = asyncio.Event()
        self.main_task = self.loop.create_task(self._main())
        self._ready.set()
        try:
            self.loop.run_until_complete(self.main_task)
        except asyncio.CancelledError:
            pass
        finally:
            for task in asyncio.all_tasks(self.loop):
                task.cancel()
            self.loop.run_until_complete(self.loop.shutdown_asyncgens())
            self.loop.close()

    async def _main(self):
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(self._media_loop())
            tasks.create_task(self._hardware_loop())
            tasks.create_task(self._calendar_loop())
            tasks.create_task(self._weather_loop())

    async def _media_loop(self):
        while True:
            try:
                items, selected = await self.media.refresh()
                self._publish(media=items, selected=selected, media_error="")
            except Exception as exc:
                self._publish(media_error="Windows media sessions unavailable" if not isinstance(exc, ImportError)
                              else "Install the Windows media bindings")
            await asyncio.sleep(2)

    async def _hardware_loop(self):
        while True:
            try:
                snapshot = await asyncio.to_thread(self.hardware.refresh)
                self._publish(hardware=snapshot)
            except Exception:
                pass
            await asyncio.sleep(2)

    async def _calendar_loop(self):
        while True:
            try:
                self._publish(events=await asyncio.to_thread(self.calendar.refresh))
            except Exception:
                pass
            await asyncio.sleep(20)

    async def _weather_loop(self):
        while True:
            self.weather_refresh.clear()
            generation=self._weather_generation
            if self.city or self.permission:
                try:
                    snapshot = await self.weather.refresh(self.city)
                    if generation==self._weather_generation:
                        self._publish(weather=snapshot)
                except PermissionError:
                    if generation==self._weather_generation:
                        self._publish(weather=Weather(error="Windows location access is off"))
                except TimeoutError:
                    if generation==self._weather_generation:
                        self._publish(weather=replace(self.view.weather, error="Location or weather timed out; retrying"))
                except Exception:
                    if generation==self._weather_generation:
                        self._publish(weather=replace(self.view.weather, error="Weather unavailable; retrying"))
            try:
                await asyncio.wait_for(self.weather_refresh.wait(), 600)
            except TimeoutError:
                pass

    def _schedule(self, callback):
        if self.loop and self._ready.is_set() and not self._closed.is_set():
            self.loop.call_soon_threadsafe(callback)

    def select(self, token):
        def choose():
            if any(item.id == token for item in self.view.media):
                self.media.selected = token
                self._publish(selected=token, notice="")
        self._schedule(choose)

    def request_weather(self, city=None, permission=None):
        def request():
            self._weather_generation+=1
            if city is not None:
                self.city = city.strip()
                self.settings["weather_city"] = self.city
                atomic_json(self.settings_path, self.settings)
            if permission is not None:
                self.permission = permission
            self._publish(weather=replace(self.view.weather, error="Updating weather…"))
            self.weather_refresh.set()
        self._schedule(request)

    def location_unavailable(self, message):
        self._schedule(lambda: self._publish(weather=replace(self.view.weather, error=message)))

    async def _command(self, action, target):
        try:
            accepted = await self.media.command(action, target)
            item = next((item for item in self.view.media if item.id==target),None)
            print(f"[media] {item.app if item else 'closed player'}: {action}; accepted={accepted}")
            self._publish(notice="" if accepted else "Player rejected control")
            items, selected = await self.media.refresh()
            self._publish(media=items, selected=selected)
            return accepted
        except Exception:
            self._publish(notice="Player is unavailable")
            return False

    def send_command(self, action, target=None):
        if self.loop and not self._closed.is_set():
            asyncio.run_coroutine_threadsafe(self._command(action, target or self.view.selected), self.loop)

    def voice_command(self, action):
        if not self.view.selected or self.loop is None or self._closed.is_set():
            return None
        future = asyncio.run_coroutine_threadsafe(self._command(action, self.view.selected), self.loop)
        try:
            return bool(future.result(timeout=5))
        except Exception:
            return False

    def add_event(self, when, title):
        async def add():
            await asyncio.to_thread(self.calendar.add, when, title)
            self._publish(events=await asyncio.to_thread(self.calendar.refresh))
        if self.loop and not self._closed.is_set():
            asyncio.run_coroutine_threadsafe(add(), self.loop)

    def stop(self):
        global _active
        if _active is self:
            _active = None
        self._closed.set()
        if self.loop and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.main_task.cancel)
        if self.thread:
            self.thread.join(timeout=.5)
