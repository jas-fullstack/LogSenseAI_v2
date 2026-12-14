import json

from botocore.stub import ANY, Stubber

from read_application_logs import app


def test_requires_log_group():
    response = app.lambda_handler({}, None)

    assert response["statusCode"] == 400


def test_returns_events():
    with Stubber(app.logs) as aws:
        aws.add_response(
            "filter_log_events",
            {"events": [{"timestamp": 1000, "message": "ERROR boom\n"}]},
            {"logGroupName": "/aws/lambda/a", "startTime": ANY, "filterPattern": "ERROR"},
        )

        event = {"queryStringParameters": {"log_group": "/aws/lambda/a", "filter": "ERROR", "limit": "5"}}
        response = app.lambda_handler(event, None)

    body = json.loads(response["body"])
    assert response["statusCode"] == 200
    assert body["events"] == [{"timestamp": 1000, "message": "ERROR boom"}]
