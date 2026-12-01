"""Read Windows media sessions and hardware; never starts playback or requests location."""
import asyncio
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))


async def main():
    from nova.ui.providers import MediaProvider, HardwareProvider
    from winrt.windows.devices.geolocation import Geolocator
    provider=MediaProvider()
    try:
        media,selected=await provider.refresh()
        print(json.dumps({"media_sessions":len(media),"players":[{"app":item.app,"playing":item.playing,
            "has_title":bool(item.title),"can_toggle":item.can_toggle} for item in media]}))
    except Exception as exc:
        print(f"Media API error: {type(exc).__name__}: {exc}")
    hardware=HardwareProvider().refresh()
    print(json.dumps({"ram_gb":round(hardware.ram_total),"gpu_metrics":hardware.gpu is not None,
                      "gpu_temperature_available":hardware.gpu_temp is not None}))
    print("Geolocator API present:",hasattr(Geolocator,"request_access_async"))
    print("Location permission is requested only by the GUI; not by this diagnostic.")


if __name__=="__main__":
    asyncio.run(main())
