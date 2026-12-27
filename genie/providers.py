"""Configurable OpenAI-compatible LLM provider helpers & honest cost tracking (Phase 6)."""

from __future__ import annotations

from typing import Any

from config import get_settings

# (base_url, default_model)
PROVIDER_DEFAULTS: dict[str, tuple[str, str]] = {
    "gemini": (
        "https://generativelanguage.googleapis.com/v1beta/openai",
        "gemini-2.5-flash",
    ),
    "groq": (
        "https://api.groq.com/openai/v1",
        "llama-3.3-70b-versatile",
    ),
    "openrouter": (
        "https://openrouter.ai/api/v1",
        "google/gemini-2.5-flash",
    ),
}

# Known per-1M token USD pricing (input, output). Models not listed return cost_usd=None ("unknown").
MODEL_PRICING_USD_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-flash-lite": (0.075, 0.30),
    "gemini-2.5-pro": (1.25, 10.0),
    "llama-3.3-70b-versatile": (0.59, 0.79),
    "google/gemini-2.5-flash": (0.15, 0.60),
    "gpt-4o-mini": (0.15, 0.60),
}


def resolve_llm_config() -> dict[str, Any] | None:
    """Resolve active LLM configuration respecting GENIE_AGENT_MODE (auto | llm | deterministic)."""
    s = get_settings()
    if s.genie_agent_mode == "deterministic":
        return None
    api_key = s.llm_api_key.strip()
    if not api_key:
        return None
    provider = s.llm_provider.strip().lower()
    preset_url, preset_model = PROVIDER_DEFAULTS.get(
        provider, ("https://api.openai.com/v1", "gpt-4o-mini")
    )
    # Strip accidental internal whitespace in model name (e.g. "gemini-3.5- flash" -> "gemini-3.5-flash")
    raw_model = s.llm_model.strip() or preset_model
    model = "".join(raw_model.split())
    return {
        "provider": provider,
        "api_key": api_key,
        "base_url": (s.llm_base_url.strip() or preset_url).rstrip("/"),
        "model": model,
        "timeout_s": s.genie_provider_timeout_seconds,
        "max_retries": s.genie_max_retries,
        "temperature": s.genie_temperature,
        "max_tool_rounds": s.genie_max_tool_rounds,
        "max_tool_calls": s.genie_max_tool_calls,
        "history_turns": s.genie_history_turns,
        "agent_mode": s.genie_agent_mode,
    }


def estimate_cost(model: str, tokens_in: int, tokens_out: int) -> tuple[float | None, str]:
    """Return (cost_usd, cost_status). Unknown models honestly return (None, 'unknown')."""
    if tokens_in == 0 and tokens_out == 0:
        return 0.0, "no_provider_calls"
    clean_model = model.removeprefix("models/").strip()
    rates = MODEL_PRICING_USD_PER_1M.get(clean_model)
    if rates is None:
        return None, "unknown"
    rate_in, rate_out = rates
    cost = round((tokens_in * rate_in + tokens_out * rate_out) / 1_000_000, 6)
    return cost, "estimated_live"
