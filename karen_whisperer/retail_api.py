"""The one place that calls the retail backend (reachy_edge). Failures come back as ``{"error": ...}``."""

import os
import logging
from typing import Any

import httpx


logger = logging.getLogger(__name__)

DEFAULT_RETAIL_API_URL = "http://localhost:8080"
DEFAULT_RETAIL_API_TIMEOUT = 5.0
SERVICE_UNAVAILABLE = "service_unavailable"


def retail_api_url() -> str:
    """Return the backend's base URL, read from the environment on every call."""
    return (os.getenv("RETAIL_API_URL") or DEFAULT_RETAIL_API_URL).rstrip("/")


def retail_api_timeout() -> float:
    """Return the request timeout in seconds, read from the environment on every call."""
    try:
        return float(os.getenv("RETAIL_API_TIMEOUT") or DEFAULT_RETAIL_API_TIMEOUT)
    except ValueError:
        return DEFAULT_RETAIL_API_TIMEOUT


async def get_json(
    path: str,
    params: dict[str, Any] | None = None,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """GET ``path`` from the retail backend and return its JSON object. Never raises."""
    url = f"{retail_api_url()}{path}"
    try:
        async with httpx.AsyncClient(timeout=retail_api_timeout(), transport=transport) as client:
            response = await client.get(url, params=params)
            response.raise_for_status()
            data = response.json()
        if not isinstance(data, dict):
            raise ValueError(f"expected a JSON object, got {type(data).__name__}")
        return data
    except (httpx.ConnectError, httpx.TimeoutException) as exc:
        logger.warning("Retail backend not reachable at %s: %s", url, type(exc).__name__)
        return {"error": SERVICE_UNAVAILABLE}
    except Exception as exc:
        logger.error("Retail backend request to %s failed: %s", url, exc)
        return {"error": f"{type(exc).__name__}: {exc}"}


def clamp(value: Any, low: int, high: int, default: int) -> int:
    """Return ``value`` as an integer within ``low``..``high``, or ``default`` when it is not a number."""
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return default
