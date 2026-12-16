import json

import pytest

from simulate_errors.app import lambda_handler


def call(kind=None):
    event = {"queryStringParameters": {"type": kind} if kind else None}
    return lambda_handler(event, None)


def test_lists_types_when_no_type():
    resp = call()
    assert resp["statusCode"] == 200
    assert "handled" in json.loads(resp["body"])["types"]


def test_handled_returns_500_and_logs_error(caplog):
    resp = call("handled")
    assert resp["statusCode"] == 500
    assert "could not calculate average order value" in caplog.text


def test_unhandled_raises():
    with pytest.raises(ValueError):
        call("unhandled")


def test_validation_returns_400():
    assert call("validation")["statusCode"] == 400


def test_warning_returns_200():
    assert call("warning")["statusCode"] == 200


def test_unknown_type_returns_400():
    resp = call("banana")
    assert resp["statusCode"] == 400
    assert "Unknown type" in json.loads(resp["body"])["error"]