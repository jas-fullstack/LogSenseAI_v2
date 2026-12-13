import json

from hello.app import lambda_handler


def test_default_name():
    resp = lambda_handler({}, None)
    assert resp["statusCode"] == 200
    assert json.loads(resp["body"]) == {"message": "Hello, World! Welcome to LogSenseAI."}


def test_name_from_query_string():
    event = {"queryStringParameters": {"name": "Sam"}}
    resp = lambda_handler(event, None)
    assert json.loads(resp["body"])["message"] == "Hello, Sam! Welcome to LogSenseAI."


def test_null_query_string_params():
    # API Gateway sends null when there are no query params
    resp = lambda_handler({"queryStringParameters": None}, None)
    assert resp["statusCode"] == 200
