import json

from botocore.stub import Stubber

from list_log_groups import app


def test_lists_log_groups():
    with Stubber(app.logs) as aws:
        aws.add_response("describe_log_groups", {"logGroups": [{"logGroupName": "/aws/lambda/a", "storedBytes": 10}]})

        response = app.lambda_handler({}, None)

    body = json.loads(response["body"])
    assert response["statusCode"] == 200
    assert body["count"] == 1
    assert body["logGroups"][0]["name"] == "/aws/lambda/a"


def test_passes_prefix():
    with Stubber(app.logs) as aws:
        aws.add_response("describe_log_groups", {"logGroups": []}, {"logGroupNamePrefix": "/aws/lambda"})

        app.lambda_handler({"queryStringParameters": {"prefix": "/aws/lambda"}}, None)

        aws.assert_no_pending_responses()
