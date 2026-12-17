# GET /simulate-error              -> list of error types
# GET /simulate-error?type=handled -> produce that kind of error on purpose
import json
import logging
import time

import boto3
from botocore.exceptions import ClientError

# logging (not print) adds a level to each line: [INFO], [WARNING], [ERROR].
# The dashboard colours lines by these levels.
logger = logging.getLogger()
logger.setLevel(logging.INFO)

ERROR_TYPES = {
    "handled": "Catches an exception, logs it as ERROR and returns HTTP 500",
    "unhandled": "Raises an exception and lets the Lambda crash",
    "validation": "Rejects bad input with HTTP 400 and a WARNING",
    "permission": "Calls S3 without IAM permission (AccessDenied)",
    "timeout": "Runs longer than the function's time limit",
    "warning": "Succeeds, but logs a WARNING",
}


def respond(status, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }


def lambda_handler(event, context):
    params = event.get("queryStringParameters") or {}
    kind = params.get("type")

    if not kind:
        return respond(200, {"types": ERROR_TYPES})

    logger.info("simulate-error invoked: type=%s", kind)

    if kind == "handled":
        try:
            orders = 0
            average = 1200 / orders  # ZeroDivisionError
        except ZeroDivisionError:
            # logger.exception = ERROR level + the full traceback
            logger.exception("Handled error: could not calculate average order value")
            return respond(500, {"error": "Could not calculate average order value (handled error)"})

    if kind == "unhandled":
        # Nothing catches this: Lambda logs the traceback and API Gateway returns HTTP 500.
        raise ValueError("Unhandled error: order total cannot be negative (-42.50)")

    if kind == "validation":
        logger.warning("Validation failed: 'quantity' must be a positive number, got -3")
        return respond(400, {"error": "quantity must be a positive number"})

    if kind == "permission":
        try:
            # This function's IAM role has NO S3 permission, so AWS refuses.
            boto3.client("s3").list_buckets()
            return respond(200, {"message": "S3 call worked (this role has S3 access)"})
        except ClientError as error:
            code = error.response["Error"]["Code"]
            logger.exception("AWS call failed: s3:ListBuckets returned %s", code)
            return respond(500, {"error": f"AWS refused the request: {code}"})

    if kind == "timeout":
        # Sleep 2 seconds past the time limit. Locally there is no context: sleep 1 second.
        seconds = context.get_remaining_time_in_millis() / 1000 + 2 if context else 1
        logger.warning("Starting slow report job, it will take %.0f seconds", seconds)
        time.sleep(seconds)
        return respond(200, {"message": "Finished (no time limit when run locally)"})

    if kind == "warning":
        logger.warning("Disk usage is at 91 percent, above the 90 percent threshold")
        return respond(200, {"message": "Done, but a WARNING was logged"})

    logger.warning("Unknown error type requested: %s", kind)
    return respond(400, {"error": f"Unknown type '{kind}'", "types": list(ERROR_TYPES)})