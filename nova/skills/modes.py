"""Voice-selectable performance modes for Nova's local model."""

from nova.skills.registry import skill


@skill(
    name="set_assistant_mode",
    description=("Set everyday (8B), smart (14B), heavy, experimental (2B), gaming (4B), "
                 "done gaming (restore previous), or automatic VRAM ladder mode."),
    parameters={
        "type": "object",
        "properties": {"mode": {"type": "string", "enum": ["everyday", "smart", "heavy", "experimental", "work", "gaming", "done gaming", "automatic"]}},
        "required": ["mode"],
    },
    examples=["work mode", "gaming mode", "automatic mode"],
)
def set_assistant_mode(args: dict) -> str:
    mode = (args.get("mode") or "").strip().lower()
    from nova.brain import model_ladder
    from nova.brain.model_policy import enter_gaming, leave_gaming, switch
    from nova.config import EVERYDAY_MODEL, SMART_MODEL, HEAVY_MODEL, EXPERIMENTAL_MODEL
    from nova.utils.cli import print_status

    if mode in {"default", "normal", "everyday", "fast"}:
        return switch(EVERYDAY_MODEL)
    if mode in {"smart", "14b"}:
        return switch(SMART_MODEL)
    if mode in {"heavy", "work", "31b", "big"}:
        return switch(HEAVY_MODEL)
    if mode in {"experimental", "2b"}:
        return switch(EXPERIMENTAL_MODEL)
    if mode == "gaming":
        return enter_gaming()
    if mode in {"done gaming", "stop gaming", "gaming over"}:
        return leave_gaming()
    if mode in {"automatic", "auto"}:
        model_ladder._state["enabled"] = True
        model_ladder.unpin()
        tag = model_ladder.apply(
            force=True, on_switch=lambda old, new: print_status(f"brain: {old} -> {new} (automatic)")
        )
        return (f"Automatic mode is back on. I'm using {tag}." if tag
                else "Automatic mode is back on; I'll keep the current brain until GPU telemetry is available.")
    return "Choose everyday, smart, heavy, gaming, done gaming, or experimental mode."
