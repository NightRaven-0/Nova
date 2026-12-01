"""Read-only by default; --test-player briefly tests and restores one player's state."""
import argparse
import asyncio
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))


async def exercise_player(provider, app):
    matches=[item for item in (await provider.refresh())[0] if item.app.casefold()==app.casefold()]
    if len(matches)!=1:
        raise RuntimeError(f"Expected one session for {app}; found {len(matches)}")
    item=matches[0]
    session=provider.handles[item.id]
    original=int(session.get_playback_info().playback_status)
    if original not in (4,5):
        raise RuntimeError("Test only supports an actively playing or paused player")
    expected=5 if original==4 else 4
    result={"app":item.app,"original_status":original}
    async def wait_status(status):
        for _ in range(20):
            if int(session.get_playback_info().playback_status)==status:
                return True
            await asyncio.sleep(.1)
        return False
    try:
        result["accepted"]=await provider.command("play_pause",item.id)
        result["changed"]=await wait_status(expected)
        result["observed_status"]=int(session.get_playback_info().playback_status)
    finally:
        # Restore explicitly, never toggle: a failed test must not invert the state.
        restore=session.try_play_async if original==4 else session.try_pause_async
        async with asyncio.timeout(4):
            result["restore_accepted"]=bool(await restore())
        result["restored"]=await wait_status(original)
        print(json.dumps({"play_pause_test":result}))
    if not result.get("changed") or not result.get("restored"):
        raise RuntimeError("Windows did not confirm the requested playback states")


async def main(test_player=None):
    from nova.ui.providers import MediaProvider, HardwareProvider
    from winrt.windows.devices.geolocation import Geolocator
    provider=MediaProvider()
    try:
        media,selected=await provider.refresh()
        print(json.dumps({"media_sessions":len(media),"players":[{"app":item.app,"playing":item.playing,
            "has_title":bool(item.title),"can_toggle":item.can_toggle,
            "controls":{name:bool(getattr(provider.handles[item.id].get_playback_info().controls,name))
                        for name in ("is_play_enabled","is_pause_enabled","is_play_pause_toggle_enabled",
                                     "is_next_enabled","is_previous_enabled")}} for item in media]}))
    except Exception as exc:
        print(f"Media API error: {type(exc).__name__}: {exc}")
    hardware=HardwareProvider().refresh()
    print(json.dumps({"ram_gb":round(hardware.ram_total),"gpu_metrics":hardware.gpu is not None,
                      "gpu_temperature_available":hardware.gpu_temp is not None}))
    print("Geolocator API present:",hasattr(Geolocator,"request_access_async"))
    print("Location permission is requested only by the GUI; not by this diagnostic.")
    if test_player:
        await exercise_player(provider,test_player)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-player",help="Briefly change and restore this player's playback state")
    args=parser.parse_args()
    asyncio.run(main(args.test_player))
