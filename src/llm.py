import json
import asyncio
import structlog
from openai import AsyncOpenAI, NotFoundError

from src.config import settings

log = structlog.get_logger(__name__)

# DeepSeek V4 Pro pricing (per 1M tokens, as of 2025)
PRICE_PER_1K_INPUT = 0.00027   # $0.27 / 1M = $0.00027 / 1K
PRICE_PER_1K_OUTPUT = 0.00110  # $1.10 / 1M = $0.00110 / 1K

_running_cost_usd: float = 0.0
_active_model: str | None = None


class BudgetExceededError(Exception):
    """Raised when the running LLM cost exceeds the configured budget cap."""
    pass


def _update_cost(usage) -> None:
    global _running_cost_usd
    if usage is None:
        return
    prompt_tokens = getattr(usage, "prompt_tokens", 0) or 0
    completion_tokens = getattr(usage, "completion_tokens", 0) or 0
    cost = (prompt_tokens / 1000) * PRICE_PER_1K_INPUT + (completion_tokens / 1000) * PRICE_PER_1K_OUTPUT
    _running_cost_usd += cost
    log.debug("llm_cost_update", prompt_tokens=prompt_tokens, completion_tokens=completion_tokens, incremental_usd=round(cost, 6), total_usd=round(_running_cost_usd, 4))


def _check_budget() -> None:
    if _running_cost_usd > settings.max_cost_usd:
        raise BudgetExceededError(f"Budget exceeded: ${_running_cost_usd:.4f} > ${settings.max_cost_usd:.2f}")


def get_running_cost() -> float:
    return _running_cost_usd


def _get_client() -> AsyncOpenAI:
    return AsyncOpenAI(
        api_key=settings.deepseek_api_key,
        base_url="https://api.deepseek.com/v1",
    )


def _get_model() -> str:
    global _active_model
    if _active_model is None:
        _active_model = settings.deepseek_model
    return _active_model


async def _chat_complete(messages: list[dict], response_format: dict | None = None, temperature: float = 0.1, thinking: bool = False) -> str:
    """Core LLM call with model fallback and budget enforcement."""
    _check_budget()

    client = _get_client()
    model = _get_model()

    kwargs = dict(
        model=model,
        messages=messages,
        temperature=temperature,
    )
    if response_format:
        kwargs["response_format"] = response_format

    max_retries = 3
    for attempt in range(max_retries):
        try:
            resp = await client.chat.completions.create(**kwargs)
            _update_cost(resp.usage)
            return resp.choices[0].message.content
        except NotFoundError:
            global _active_model
            if model == settings.deepseek_model:
                log.warning("model_not_found_falling_back", model=model, fallback=settings.deepseek_fallback_model)
                _active_model = settings.deepseek_fallback_model
                kwargs["model"] = _active_model
                model = _active_model
                continue
            raise
        except Exception as e:
            if "429" in str(e) or "rate" in str(e).lower():
                wait = 2 ** attempt
                log.warning("rate_limit_backoff", attempt=attempt, wait_seconds=wait)
                await asyncio.sleep(wait)
                continue
            raise

    raise RuntimeError(f"LLM call failed after {max_retries} retries")


async def smoke_test() -> str:
    """Verify DeepSeek connectivity. Returns model name used."""
    resp = await _chat_complete(
        messages=[{"role": "user", "content": "Reply with exactly: OK"}],
        temperature=0.0,
    )
    return f"model={_get_model()} response={resp.strip()}"
