"""The three retail-backend tools: success results are pinned, and every failure returns an error."""

import asyncio
from typing import Any
from collections.abc import Callable

import httpx
import pytest
from reachy_mini_conversation_app.tools import core_tools

from karen_whisperer.retail_api import get_json


Handler = Callable[[httpx.Request], httpx.Response]

WASHER_FLUID = {
    "sku": "FUEL-WASH-007",
    "name": "Rain-X Windshield Washer Fluid",
    "category": "Automotive",
    "location": "Aisle 1 - Auto",
    "price": 6.99,
    "description": "All-season washer fluid",
    "relevance_score": 0.9,
}
COFFEE_PROMO = {
    "id": "promo-1",
    "description": "Any size coffee for a dollar",
    "sku": "SNACK-COFFEE-301",
    "category": "Beverages",
    "discount_percent": 50,
    "priority": 1,
}


def serve(monkeypatch: pytest.MonkeyPatch, handler: Handler) -> list[httpx.Request]:
    """Answer every retail backend request with ``handler`` and return the requests it saw."""
    requests: list[httpx.Request] = []
    real_client = httpx.AsyncClient

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    def client(**kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = httpx.MockTransport(respond)
        return real_client(**kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", client)
    return requests


def call(name: str, **arguments: Any) -> dict[str, Any]:
    """Run one tool the way the conversation app would, without a robot."""
    core_tools.initialize_tools(instance_path=None)
    result: dict[str, Any] = asyncio.run(core_tools.get_tools()[name](None, **arguments))
    return result


def test_lookup_product_returns_the_products_the_backend_found(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = serve(
        monkeypatch,
        lambda request: httpx.Response(
            200, json={"products": [WASHER_FLUID], "query": "washer", "search_time_ms": 1.5, "cache_hit": True}
        ),
    )

    result = call("lookup_product", query="washer fluid", max_results=2)

    assert result == {
        "found": True,
        "product_count": 1,
        "products": [WASHER_FLUID],
        "search_time_ms": 1.5,
        "cache_hit": True,
    }
    assert requests[0].url.path == "/api/products/search"
    assert dict(requests[0].url.params) == {"q": "washer fluid", "limit": "2"}


def test_lookup_product_says_so_when_nothing_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    serve(monkeypatch, lambda request: httpx.Response(200, json={"products": [], "result_count": 0}))

    result = call("lookup_product", query="oat milk")

    assert result == {"found": False, "message": "No products found matching 'oat milk'.", "products": []}


def test_get_active_promos_passes_the_sku_through(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = serve(monkeypatch, lambda request: httpx.Response(200, json={"promos": [COFFEE_PROMO], "count": 1}))

    result = call("get_active_promos", product_sku="SNACK-COFFEE-301", limit=2)

    assert result == {"has_promos": True, "promo_count": 1, "promos": [COFFEE_PROMO]}
    assert requests[0].url.path == "/api/promos/active"
    assert dict(requests[0].url.params) == {"limit": "2", "product_sku": "SNACK-COFFEE-301"}


def test_get_active_promos_says_so_when_there_are_none(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = serve(monkeypatch, lambda request: httpx.Response(200, json={"promos": [], "count": 0}))

    result = call("get_active_promos")

    assert result == {"has_promos": False, "message": "No active promotions right now.", "promos": []}
    assert dict(requests[0].url.params) == {"limit": "3"}


def test_get_store_info_returns_the_backend_answer_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    store = {"store_id": "store-1", "name": "Truck Stop", "hours": "6am to midnight", "categories": ["Fuel"]}
    requests = serve(monkeypatch, lambda request: httpx.Response(200, json=store))

    assert call("get_store_info") == store
    assert requests[0].url.path == "/api/store/info"


def test_out_of_range_limits_are_clamped_to_what_the_backend_accepts(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = serve(monkeypatch, lambda request: httpx.Response(200, json={"products": [], "promos": []}))

    call("lookup_product", query="coffee", max_results=50)
    call("lookup_product", query="coffee", max_results=0)
    call("lookup_product", query="coffee", max_results="lots")
    call("get_active_promos", limit=50)

    assert [request.url.params["limit"] for request in requests] == ["20", "1", "3", "10"]


def connection_refused(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("connection refused", request=request)


def timed_out(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("timed out", request=request)


FAILURES = {
    "backend down": (connection_refused, "service_unavailable"),
    "backend slow": (timed_out, "service_unavailable"),
    "server error": (lambda request: httpx.Response(500, text="boom"), "HTTPStatusError"),
    "rejected request": (lambda request: httpx.Response(422, json={"detail": "bad limit"}), "HTTPStatusError"),
    "not json": (lambda request: httpx.Response(200, text="<html>"), "JSONDecodeError"),
    "not an object": (lambda request: httpx.Response(200, json=["a", "list"]), "ValueError"),
}


@pytest.mark.parametrize("failure", FAILURES)
def test_get_json_reports_every_failure_as_an_error_without_raising(failure: str) -> None:
    handler, expected = FAILURES[failure]

    result = asyncio.run(get_json("/api/store/info", transport=httpx.MockTransport(handler)))

    assert list(result) == ["error"]
    assert result["error"].startswith(expected)


def test_get_json_returns_the_decoded_object_and_reads_the_url_at_call_time(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[httpx.URL] = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request.url)
        return httpx.Response(200, json={"ok": True})

    monkeypatch.setenv("RETAIL_API_URL", "http://backend.test:9999/")
    result = asyncio.run(get_json("/api/store/info", {"a": 1}, transport=httpx.MockTransport(respond)))

    assert result == {"ok": True}
    assert str(seen[0]) == "http://backend.test:9999/api/store/info?a=1"


@pytest.mark.parametrize("failure", FAILURES)
@pytest.mark.parametrize("tool", ["lookup_product", "get_active_promos", "get_store_info"])
def test_every_retail_tool_failure_carries_an_error_and_a_message(
    monkeypatch: pytest.MonkeyPatch, tool: str, failure: str
) -> None:
    handler, expected = FAILURES[failure]
    serve(monkeypatch, handler)

    result = call(tool, **({"query": "coffee"} if tool == "lookup_product" else {}))

    assert result["error"].startswith(expected)
    assert result["message"]
    assert not result.get("found") and not result.get("has_promos")


def test_store_info_invents_nothing_when_the_backend_is_down(monkeypatch: pytest.MonkeyPatch) -> None:
    serve(monkeypatch, connection_refused)

    assert set(call("get_store_info")) == {"error", "message"}
