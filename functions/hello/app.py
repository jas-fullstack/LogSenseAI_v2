# GET /hello?name=Sam  ->  {"message": "Hello, Sam! Welcome to LogSenseAI."}
import json


def lambda_handler(event, context):
    params = event.get("queryStringParameters") or {}
    name = params.get("name", "World")

    print(f"hello invoked for name={name}")  # print() goes to CloudWatch Logs

    return {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps({"message": f"Hello, {name}! Welcome to LogSenseAI."}),
    }
