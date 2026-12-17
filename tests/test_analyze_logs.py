import json
from types import SimpleNamespace

import pytest

import analyze_logs.app as app

ANALYSIS = {
    "summary": "Division by zero when calculating the average order value.",
    "severity": "high",
    "errorType": "ZeroDivisionError",
    "rootCause": "orders is 0.",
    "solution": ["Check orders > 0 before dividing."],
    "codeFix": "average = 1200 / orders if orders else 0",
}


class FakeClaude:
    """A stand-in for the Anthropic client: returns a fixed answer, never calls the internet."""

    def __init__(self, text, stop_reason="end_turn"):
        self.calls = []
        self.response = SimpleNamespace(
            stop_reason=stop_reason,
            content=[SimpleNamespace(type="text", text=text)],
            usage=SimpleNamespace(input_tokens=100, output_tokens=50),
        )
        self.messages = SimpleNamespace(create=self.create)

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


@pytest.fixture(autouse=True)
def no_aws(monkeypatch):
    monkeypatch.setattr(app, "nearby_lines", lambda log_group, timestamp: [])
    monkeypatch.setattr(app, "source_snippets", lambda log_group, text: "")
    monkeypatch.setattr(app, "_cache", {})


def use_claude(monkeypatch, fake):
    monkeypatch.setattr(app, "claude", lambda: fake)
    return fake


def post(body):
    return app.lambda_handler({"body": json.dumps(body)}, None)


def test_missing_fields_returns_400():
    assert post({"logGroup": "/aws/lambda/x"})["statusCode"] == 400


def test_body_that_is_not_json_returns_400():
    assert app.lambda_handler({"body": "not json"}, None)["statusCode"] == 400


def test_returns_the_analysis(monkeypatch):
    use_claude(monkeypatch, FakeClaude(json.dumps(ANALYSIS)))
    resp = post({"logGroup": "/aws/lambda/x", "message": "ZeroDivisionError", "timestamp": 1})
    assert resp["statusCode"] == 200
    body = json.loads(resp["body"])
    assert body["errorType"] == "ZeroDivisionError"
    assert body["cached"] is False


def test_uses_haiku_with_cost_limits(monkeypatch):
    fake = use_claude(monkeypatch, FakeClaude(json.dumps(ANALYSIS)))
    post({"logGroup": "/aws/lambda/x", "message": "x" * 50_000})
    call = fake.calls[0]
    assert call["model"] == "claude-haiku-5-5"
    assert call["max_tokens"] <= 1500
    assert call["output_config"]["effort"] == "low"
    assert len(call["messages"][0]["content"]) <= app.MAX_PROMPT_CHARS + 20


def test_same_event_twice_calls_claude_once(monkeypatch):
    fake = use_claude(monkeypatch, FakeClaude(json.dumps(ANALYSIS)))
    post({"logGroup": "/aws/lambda/x", "message": "boom"})
    second = post({"logGroup": "/aws/lambda/x", "message": "boom"})
    assert len(fake.calls) == 1
    assert json.loads(second["body"])["cached"] is True


def test_refusal_returns_422(monkeypatch):
    use_claude(monkeypatch, FakeClaude("", stop_reason="refusal"))
    assert post({"logGroup": "/aws/lambda/x", "message": "error"})["statusCode"] == 422


def test_mask_hides_personal_data():
    masked = app.mask("user bob@example.com from 10.0.0.12 used sk-ant-abcdefghijklmnopqrstuvwxyz")
    assert "bob@example.com" not in masked
    assert "10.0.0.12" not in masked
    assert "abcdefghijklmnop" not in masked


def test_missing_api_key_returns_clear_error(monkeypatch):
    def no_key():
        raise app.ssm.exceptions.ParameterNotFound(
            {"Error": {"Code": "ParameterNotFound", "Message": "not found"}}, "GetParameter"
        )

    monkeypatch.setattr(app, "claude", no_key)
    resp = post({"logGroup": "/aws/lambda/x", "message": "boom"})
    assert resp["statusCode"] == 503
    assert "API key is not set up" in json.loads(resp["body"])["error"]
