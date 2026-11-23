# skills/models.py — switch which local LLM powers Nova.

from skills.registry import skill


@skill(
    name="switch_model",
    description=(
        "Switch which local LLM powers Nova's replies: 'fast' / 'small' (qwen3:4b, quicker) "
        "or 'big' / 'qwen' (qwen3:8b, smarter). Use when the user asks to change the "
        "model, brain, or AI."
    ),
    parameters={
        "type": "object",
        "properties": {
            "model": {
                "type": "string",
                "description": "A friendly name (fast, small, big, qwen) or an exact Ollama tag like qwen3:4b.",
            }
        },
        "required": ["model"],
    },
    examples=["switch to the fast model", "use the big model", "go back to automatic"],
)
def switch_model(args: dict) -> str:
    model = (args.get("model") or "").strip()
    if not model:
        return "Which model? For example fast, medium, big, or automatic."
    from brain import model_ladder  # late imports avoid a circular import
    from brain.gpt_llm import get_active_model, resolve_model_name, set_active_model, warm_up_model
    from utils.cli import print_status

    if model.lower() in ("auto", "automatic", "ladder", "whatever fits", "default"):
        model_ladder.unpin()
        tag = model_ladder.apply(
            force=True, on_switch=lambda old, new: print_status(f"brain: {old} -> {new} (automatic)")
        )
        if not tag:
            return "Automatic model picking is off, so I'm staying on the configured brain."
        return f"Back on automatic — running {tag}, and I'll step down if the GPU gets busy."

    installed = model_ladder.installed_tags(refresh=True)
    if installed is None:
        return "I can't reach Ollama right now, so I kept the current brain."
    tag = resolve_model_name(model, installed)
    if tag not in installed:
        return f"I don't have {tag} pulled yet, so I'm staying on what I've got."
    old = get_active_model()
    set_active_model(tag)
    model_ladder.note_manual_switch(tag)
    if old != tag:
        model_ladder.unload(old)
        print_status(f"brain: {old} -> {tag} (requested)")
    warm_up_model()
    return f"Okay, switching my brain to {tag}. It takes effect now."
