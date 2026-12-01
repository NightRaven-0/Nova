"""Immutable snapshots shared by background providers and the desktop view."""
from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class MediaItem:
    id: str
    app: str
    title: str = "Nothing playing"
    artist: str = ""
    playing: bool = False
    position: float = 0
    duration: float = 0
    sampled: float = 0
    artwork: bytes = b""
    can_toggle: bool = False
    can_previous: bool = False
    can_next: bool = False


@dataclass(frozen=True)
class Hardware:
    cpu: float = 0
    ram: float = 0
    ram_used: float = 0
    ram_total: float = 0
    gpu: float | None = None
    vram_used: float | None = None
    vram_total: float | None = None
    gpu_temp: float | None = None
    cpu_temp: float | None = None
    disk: float = 0
    disk_read: float = 0
    disk_write: float = 0
    upload: float = 0
    download: float = 0
    uptime: float = 0


@dataclass(frozen=True)
class Weather:
    available: bool = False
    location: str = "Device location"
    temperature: float = 0
    feels: float = 0
    humidity: float = 0
    wind: float = 0
    code: int = 0
    high: float = 0
    low: float = 0
    updated: float = 0
    error: str = "Waiting for device location"


@dataclass(frozen=True)
class CalendarItem:
    when: datetime
    title: str
    source: str = "Calendar"


@dataclass(frozen=True)
class Dashboard:
    media: tuple[MediaItem, ...] = ()
    selected: str = ""
    media_error: str = ""
    hardware: Hardware = field(default_factory=Hardware)
    weather: Weather = field(default_factory=Weather)
    events: tuple[CalendarItem, ...] = ()
    notice: str = ""

    @property
    def current_media(self):
        return next((item for item in self.media if item.id == self.selected), self.media[0] if self.media else None)


def weather_label(code):
    if code == 0:
        return "Clear skies"
    if code in (1, 2):
        return "Partly cloudy"
    if code == 3:
        return "Overcast"
    if code in (45, 48):
        return "Foggy"
    if code in (51, 53, 55, 56, 57):
        return "Light drizzle"
    if code in (61, 63, 65, 66, 67, 80, 81, 82):
        return "Rain"
    if code in (71, 73, 75, 77, 85, 86):
        return "Snow"
    if code in (95, 96, 99):
        return "Thunderstorms"
    return "Current conditions"
