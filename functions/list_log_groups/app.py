# GET /log-groups                    -> all log groups
# GET /log-groups?prefix=/aws/lambda -> only names starting with the prefix
import json

import boto3

logs = boto3.client("logs")


def lambda_handler(event, context):
    params = event.get("queryStringParameters") or {}

    options = {}
    if params.get("prefix"):
        options["logGroupNamePrefix"] = params["prefix"]

    # AWS returns results in pages; the paginator fetches them all.
    groups = []
    for page in logs.get_paginator("describe_log_groups").paginate(**options):
        for group in page["logGroups"]:
            groups.append({
                "name": group["logGroupName"],
                "storedBytes": group.get("storedBytes"),
                "retentionInDays": group.get("retentionInDays"),
            })

    return {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps({"count": len(groups), "logGroups": groups}),
    }
