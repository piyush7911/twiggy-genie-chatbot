"""LLM provider setup and OpenAI Agents SDK model factory."""

from typing import Any

from agents import OpenAIChatCompletionsModel, RunConfig, set_tracing_disabled
from agents.models.interface import Model
from openai import AsyncOpenAI

from app.settings import settings

set_tracing_disabled(True)

_test_model: Model | None = None


def set_test_model(model: Model | None):
    """Install a test-scoped Model override cleanly across worker threads."""
    global _test_model
    previous = _test_model
    _test_model = model
    return previous


def reset_test_model(previous: Any) -> None:
    """Restore a previous Model override."""
    global _test_model
    _test_model = previous


def has_live_llm() -> bool:
    """Return True when an OpenAI API key or test model override is active."""
    return bool(_test_model is not None or settings.openai_api_key.get_secret_value())


def provider_config() -> tuple[str, str, str] | None:
    """Return active OpenAI (base_url, api_key, model_name)."""
    openai_key = settings.openai_api_key.get_secret_value()
    if openai_key:
        return settings.openai_base_url, openai_key, settings.openai_model
    return None


def get_agent_model() -> Model:
    """Construct an OpenAI Agents SDK Model from active configuration or test override."""
    if _test_model is not None:
        return _test_model
    config = provider_config()
    if not config:
        raise RuntimeError("No LLM provider key is configured")
    base_url, api_key, model_name = config
    client = AsyncOpenAI(
        base_url=base_url.rstrip("/"),
        api_key=api_key,
        timeout=18.0,
        max_retries=2,
    )
    return OpenAIChatCompletionsModel(model=model_name, openai_client=client)


def build_run_config(workflow_name: str = "Twiggy Genie") -> RunConfig:
    """Return a clean, tracing-disabled RunConfig using the active chat model."""
    return RunConfig(
        model=get_agent_model(),
        tracing_disabled=True,
        workflow_name=workflow_name,
    )
