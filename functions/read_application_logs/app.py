# GET /logs?log_group=/aws/lambda/logsenseai-hello            -> last 60 minutes
# GET /logs?log_group=...&minutes=15&limit=100&filter=ERROR   -> optional settings
import json
import time

import boto3

logs = boto3.client("logs")


def respond(status, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }


def lambda_handler(event, context):
    params = event.get("queryStringParameters") or {}

    log_group = params.get("log_group")
    if not log_group:
        return respond(400, {"error": "log_group is required"})

    minutes = int(params.get("minutes", 60))
    limit = min(int(params.get("limit", 100)), 1000)

    options = {
        "logGroupName": log_group,
        "startTime": int((time.time() - minutes * 60) * 1000),  # milliseconds
    }
    if params.get("filter"):
        options["filterPattern"] = params["filter"]

    # Fetch pages until we have `limit` events (or there are no more).
    pages = logs.get_paginator("filter_log_events").paginate(
        **options, PaginationConfig={"MaxItems": limit}
    )
    events = []
    for page in pages:
        for event_ in page["events"]:
            events.append({"timestamp": event_["timestamp"], "message": event_["message"].rstrip()})

    return respond(200, {"logGroup": log_group, "minutes": minutes, "count": len(events), "events": events})
