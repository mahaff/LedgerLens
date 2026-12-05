import json

import httpx
import pytest

from backend.app.schemas import OcrResult
from backend.app.services import llm_extractor
from backend.app.services.extraction import extract_invoice
from ledgerlens.config import AppConfig
from tests.samples import SAMPLE_EN

CFG = AppConfig(
    supabase_url="http://localhost",
    supabase_anon_key="synthetic",
    llm_api_key="synthetic-llm-key",
    llm_model="grok-test",
)

GOOD = {
    "vendor_name": "Al Noor Supplies",
    "vendor_vat": "300000000000003",
    "invoice_number": "inv-77",
    "issue_date": "2026-11-25",
    "currency": "sar",
    "doc_type": "invoice",
    "related_invoice_number": None,
    "subtotal": "33600.00",
    "vat_amount": "5040.00",
    "total": "38640.00",
    "po_number": "po-1001",
    "iban": "SA03 8000 0000 6080 1016 7519",
    "lines": [
        {"sku": "LAP-01", "description": "Laptop", "qty": "10", "unit_price": "3360.00", "line_total": "33600.00"}
    ],
}

OCR = OcrResult.from_text(SAMPLE_EN)


class FakeResponse:
    def __init__(self, payload=None, status=200, headers=None):
        self.payload, self.status_code, self.headers = payload, status, headers or {}

    def json(self):
        return self.payload


def reply(content: dict | str) -> FakeResponse:
    text = content if isinstance(content, str) else json.dumps(content)
    return FakeResponse({"choices": [{"message": {"content": text}}]})


def bad_request() -> FakeResponse:
    return FakeResponse({"error": {"message": "response_format json_schema is not supported"}}, status=400)


def rate_limited(retry_after=None) -> FakeResponse:
    return FakeResponse({"error": "rate limit"}, status=429, headers={} if retry_after is None else {"retry-after": str(retry_after)})


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    llm_extractor.reset_capabilities()
    monkeypatch.setattr(llm_extractor, "_sleep", lambda s: SLEEPS.append(s))
    SLEEPS.clear()
    yield
    llm_extractor.reset_capabilities()


SLEEPS: list[float] = []


@pytest.fixture
def http(monkeypatch):
    """Serve queued responses in order (the last one repeats); record every request."""
    calls: list[dict] = []

    def install(*queue):
        pending = list(queue)

        def fake_post(url, headers=None, json=None, timeout=None):
            calls.append({"url": url, "headers": headers, "body": json})
            item = pending.pop(0) if len(pending) > 1 else pending[0]
            if isinstance(item, Exception):
                raise item
            return item

        monkeypatch.setattr(llm_extractor.httpx, "post", fake_post)
        return calls

    return install


def kind(call) -> str:
    return call["body"]["response_format"]["type"]


# ---- valid JSON, strict json_schema ---------------------------------------------------


def test_valid_json_schema_response_is_validated_and_grounded(http):
    calls = http(reply(GOOD))
    ex = extract_invoice(OCR, mode="llm", cfg=CFG)
    assert ex.mode == "llm" and not ex.fell_back
    assert ex.invoice_number == "INV-77" and ex.po_number == "PO-1001" and ex.currency == "SAR"
    assert ex.iban == "SA0380000000608010167519"
    assert str(ex.total) == "38640.00" and ex.flags == []
    assert ex.confidence["total"] == llm_extractor.GROUNDED
    assert ex.confidence["lines"] == llm_extractor.GROUNDED

    (call,) = calls
    assert call["url"] == "https://api.x.ai/v1/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer synthetic-llm-key"
    assert call["body"]["model"] == "grok-test"
    fmt = call["body"]["response_format"]
    assert fmt["type"] == "json_schema" and fmt["json_schema"]["strict"] is True
    assert call["body"]["messages"][1]["content"] == SAMPLE_EN  # only OCR text is sent
    assert SLEEPS == []


def test_values_not_present_in_ocr_text_get_low_confidence(http):
    http(reply({**GOOD, "total": "99999.99"}))
    ex = extract_invoice(OCR, mode="llm", cfg=CFG)
    assert ex.confidence["total"] == llm_extractor.UNGROUNDED
    assert {f.code for f in ex.flags} == {"total_mismatch"}
    assert ex.needs_review


# ---- HTTP 400: retry once with json_object -----------------------------------------------


def test_400_retries_once_with_json_object_and_schema_in_the_prompt(http):
    calls = http(bad_request(), reply(GOOD))
    ex = extract_invoice(OCR, mode="llm", cfg=CFG)
    assert [kind(c) for c in calls] == ["json_schema", "json_object"]
    assert ex.mode == "llm" and not ex.fell_back and str(ex.total) == "38640.00"

    retry = calls[1]["body"]
    assert "json_schema" not in retry["response_format"]
    system = retry["messages"][0]["content"]
    assert '"additionalProperties":false' in system and '"vendor_vat"' in system  # schema is described
    assert retry["messages"][1]["content"] == SAMPLE_EN
    assert SLEEPS == []  # a 400 is not a rate limit: no waiting


def test_grounding_and_validation_still_apply_in_json_object_mode(http):
    http(bad_request(), reply({**GOOD, "total": "99999.99"}))
    ex = extract_invoice(OCR, mode="llm", cfg=CFG)
    assert ex.mode == "llm"
    assert ex.confidence["total"] == llm_extractor.UNGROUNDED
    assert ex.confidence["invoice_number"] == llm_extractor.GROUNDED


def test_json_object_reply_wrapped_in_a_code_fence_is_accepted(http):
    http(bad_request(), reply("```json\n" + json.dumps(GOOD) + "\n```"))
    assert extract_invoice(OCR, mode="llm", cfg=CFG).mode == "llm"


def test_json_object_reply_that_violates_the_schema_falls_back_to_rules(http):
    http(bad_request(), reply({**GOOD, "unexpected": 1}))
    ex = extract_invoice(OCR, mode="llm", cfg=CFG)
    assert ex.mode == "rules" and ex.fell_back and ex.invoice_number == "INV-77"


def test_400_on_both_attempts_gives_up_after_exactly_one_retry(http):
    calls = http(bad_request())  # every request is a 400
    ex = extract_invoice(OCR, mode="llm", cfg=CFG)
    assert len(calls) == 2 and [kind(c) for c in calls] == ["json_schema", "json_object"]
    assert ex.mode == "rules" and ex.fell_back


def test_downgrade_is_remembered_so_later_calls_skip_the_failing_request(http):
    calls = http(bad_request(), reply(GOOD))
    extract_invoice(OCR, mode="llm", cfg=CFG)
    assert len(calls) == 2
    extract_invoice(OCR, mode="llm", cfg=CFG)
    assert [kind(c) for c in calls[2:]] == ["json_object"]  # straight to json_object

    llm_extractor.reset_capabilities()
    before = len(calls)
    extract_invoice(OCR, mode="llm", cfg=CFG)
    assert kind(calls[before]) == "json_schema"  # tries the strict schema again after a reset


def test_downgrade_is_not_remembered_when_the_retry_also_fails(http):
    calls = http(bad_request())
    extract_invoice(OCR, mode="llm", cfg=CFG)
    extract_invoice(OCR, mode="llm", cfg=CFG)
    assert [kind(c) for c in calls] == ["json_schema", "json_object", "json_schema", "json_object"]


def test_downgrade_is_per_model(http):
    calls = http(bad_request(), reply(GOOD))
    extract_invoice(OCR, mode="llm", cfg=CFG)
    other = CFG.model_copy(update={"llm_model": "another-model"})
    http_calls_before = len(calls)
    extract_invoice(OCR, mode="llm", cfg=other)
    assert kind(calls[http_calls_before]) == "json_schema"


# ---- HTTP 429: backoff, then fall back ------------------------------------------------------


def test_429_is_retried_with_exponential_backoff_then_succeeds(http):
    calls = http(rate_limited(), rate_limited(), reply(GOOD))
    ex = extract_invoice(OCR, mode="llm", cfg=CFG)
    assert len(calls) == 3 and all(kind(c) == "json_schema" for c in calls)
    assert SLEEPS == [1.0, 2.0]
    assert ex.mode == "llm"


def test_429_exhausts_retries_then_falls_back_to_rules(http):
    calls = http(rate_limited())
    ex = extract_invoice(OCR, mode="llm", cfg=CFG)
    assert len(calls) == llm_extractor.MAX_RETRIES_429 + 1 == 4
    assert SLEEPS == [1.0, 2.0, 4.0]
    assert ex.mode == "rules" and ex.fell_back and ex.invoice_number == "INV-77"


def test_retry_after_header_is_honoured_but_capped(http):
    http(rate_limited(retry_after=5), reply(GOOD))
    extract_invoice(OCR, mode="llm", cfg=CFG)
    assert SLEEPS == [5.0]

    SLEEPS.clear()
    http(rate_limited(retry_after=600), reply(GOOD))
    extract_invoice(OCR, mode="llm", cfg=CFG)
    assert SLEEPS == [llm_extractor.MAX_BACKOFF_S]


def test_total_wait_budget_stops_retrying(http):
    calls = http(rate_limited(retry_after=30))
    ex = extract_invoice(OCR, mode="llm", cfg=CFG)
    # 30s wait fits the 45s budget, a second 30s wait would not
    assert SLEEPS == [30.0] and len(calls) == 2
    assert ex.mode == "rules" and ex.fell_back


def test_unparseable_retry_after_still_uses_exponential_backoff(http):
    resp = FakeResponse({"error": "slow down"}, status=429, headers={"retry-after": "Wed, 21 Oct 2026 07:28:00 GMT"})
    http(resp, reply(GOOD))
    extract_invoice(OCR, mode="llm", cfg=CFG)
    assert SLEEPS == [1.0]


def test_429_on_the_json_object_retry_is_also_backed_off(http):
    calls = http(bad_request(), rate_limited(), reply(GOOD))
    ex = extract_invoice(OCR, mode="llm", cfg=CFG)
    assert [kind(c) for c in calls] == ["json_schema", "json_object", "json_object"]
    assert SLEEPS == [1.0] and ex.mode == "llm"


def test_429_then_400_then_json_object_succeeds(http):
    calls = http(rate_limited(), bad_request(), reply(GOOD))
    ex = extract_invoice(OCR, mode="llm", cfg=CFG)
    assert [kind(c) for c in calls] == ["json_schema", "json_schema", "json_object"]
    assert SLEEPS == [1.0] and ex.mode == "llm"


# ---- other failures never retry --------------------------------------------------------------


@pytest.mark.parametrize(
    "response",
    [
        FakeResponse(status=500),
        FakeResponse(status=401),
        httpx.ConnectError("offline"),
        reply("not json at all"),
        reply({**GOOD, "unexpected": 1}),  # extra key violates the strict schema
        reply({**GOOD, "total": "abc"}),  # not a number
        reply({**GOOD, "issue_date": "25 Nov"}),  # not ISO
        FakeResponse({"choices": []}),
    ],
)
def test_other_failures_fall_back_to_rules_without_retrying(http, response):
    calls = http(response)
    ex = extract_invoice(OCR, mode="llm", cfg=CFG)
    assert len(calls) == 1 and SLEEPS == []
    assert ex.mode == "rules" and ex.fell_back
    assert ex.invoice_number == "INV-77"  # rules still produce a full result


def test_llm_not_called_without_consent_or_config(http):
    calls = http(reply(GOOD))
    assert extract_invoice(OCR, mode="llm", cfg=CFG, allow_llm=False).fell_back
    unconfigured = CFG.model_copy(update={"llm_api_key": None})
    assert extract_invoice(OCR, mode="llm", cfg=unconfigured).fell_back
    assert extract_invoice(OCR, mode="rules", cfg=CFG).mode == "rules"
    assert calls == []


def test_schema_is_self_contained_and_strict():
    schema = llm_extractor.json_schema()
    assert "$ref" not in json.dumps(schema) and "$defs" not in schema
    line = schema["properties"]["lines"]["items"]
    for node in (schema, line):
        assert node["additionalProperties"] is False
        assert set(node["required"]) == set(node["properties"])
