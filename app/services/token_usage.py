"""Helpers for normalizing provider-reported LLM token usage."""


def empty_usage() -> dict:
    return {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "reported_calls": 0,
        "unreported_calls": 0,
        "available": True,
        "model": None,
        "provider": None,
    }


def unavailable_usage(provider: str | None = None, model: str | None = None) -> dict:
    return {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "reported_calls": 0,
        "unreported_calls": 1,
        "available": False,
        "model": model,
        "provider": provider,
    }


def combine_usage(*items: dict | None) -> dict:
    """Sum usage from multiple model calls without presenting missing data as zero."""
    result = empty_usage()
    providers = []
    models = []

    for item in items:
        if not item:
            continue
        result["prompt_tokens"] += int(item.get("prompt_tokens") or 0)
        result["completion_tokens"] += int(item.get("completion_tokens") or 0)
        result["total_tokens"] += int(item.get("total_tokens") or 0)
        result["reported_calls"] += int(item.get("reported_calls") or 0)
        result["unreported_calls"] += int(item.get("unreported_calls") or 0)
        if item.get("provider") and item["provider"] not in providers:
            providers.append(item["provider"])
        if item.get("model") and item["model"] not in models:
            models.append(item["model"])

    result["available"] = result["unreported_calls"] == 0
    result["provider"] = ", ".join(providers) or None
    result["model"] = ", ".join(models) or None
    return result
