# skills/models.py — switch which local LLM powers Nova.

from nova.skills.registry import skill


@skill(
    name="switch_model",
    description=(
        "Switch Nova's model on request: fast/everyday (8B), smart/medium (14B), "
        "heavy/big (configured heavy model), or experimental (2B). Use when the user asks to change the "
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
    from nova.brain import model_ladder  # late imports avoid a circular import
    from nova.brain.gpt_llm import resolve_model_name
    from nova.utils.cli import print_status

    if model.lower() == "default":
        from nova.brain.model_policy import switch
        from nova.config import EVERYDAY_MODEL
        return switch(EVERYDAY_MODEL)
    if model.lower() in ("auto", "automatic", "ladder", "whatever fits"):
        model_ladder._state["enabled"] = True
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
    from nova.brain.model_policy import switch
    return switch(tag)
