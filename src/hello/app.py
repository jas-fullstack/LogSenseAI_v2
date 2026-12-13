"""Hello-world Lambda handler for LogSenseAI v2.

Works with an API Gateway (HTTP API / REST) proxy event:
    GET /hello?name=Sam  ->  {"message": "Hello, Sam! Welcome to LogSenseAI."}
"""

import json
import logging

logger = logging.getLogger()
logger.setLevel(logging.INFO)


def lambda_handler(event, context):
    params = (event or {}).get("queryStringParameters") or {}
    name = params.get("name") or "World"

    logger.info("hello invoked for name=%s", name)

    return {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps({"message": f"Hello, {name}! Welcome to LogSenseAI."}),
    }
