"""Voice-selectable performance modes for Nova's local model."""

from skills.registry import skill


@skill(
    name="set_assistant_mode",
    description=("Set Nova's performance mode: work uses the largest installed local model, "
                 "gaming uses the smallest to preserve VRAM, and automatic restores the "
                 "VRAM-aware model ladder."),
    parameters={
        "type": "object",
        "properties": {"mode": {"type": "string", "enum": ["work", "gaming", "automatic"]}},
        "required": ["mode"],
    },
    examples=["work mode", "gaming mode", "automatic mode"],
)
def set_assistant_mode(args: dict) -> str:
    mode = (args.get("mode") or "").strip().lower()
    from brain import model_ladder
    from brain.gpt_llm import (
        get_active_model, resolve_model_name, set_active_model, smallest_installed_model, warm_up_model,
    )
    from utils.cli import print_status

    if mode in {"automatic", "auto", "default"}:
        model_ladder.unpin()
        tag = model_ladder.apply(
            force=True, on_switch=lambda old, new: print_status(f"brain: {old} -> {new} (automatic)")
        )
        return (f"Automatic mode is back on. I'm using {tag}." if tag
                else "Automatic mode is back on; I'll keep the current brain until GPU telemetry is available.")
    if mode not in {"work", "gaming"}:
        return "Choose work mode, gaming mode, or automatic mode."

    installed = model_ladder.installed_tags(refresh=True)
    if installed is None:
        return "I can't reach Ollama right now, so I kept the current mode."
    tag = (resolve_model_name("big", installed) if mode == "work"
           else smallest_installed_model(installed))
    if not tag:
        return "I couldn't find a pulled Ollama model for that mode."
    old = get_active_model()
    set_active_model(tag)
    model_ladder.note_manual_switch(tag)
    if old != tag:
        model_ladder.unload(old)
        print_status(f"brain: {old} -> {tag} ({mode} mode)")
    warm_up_model()
    if mode == "work":
        return f"Work mode on. I'm using {tag}, my largest installed brain."
    return f"Gaming mode on. I'm using {tag} to leave as much VRAM free as possible."
