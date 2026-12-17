# POST /save-logs   body: {"logGroup": "/aws/lambda/...", "timestamp": 1734567890123, "message": "...",
#                          "logStream": "...", "analysis": {summary, severity, errorType, rootCause, solution, codeFix}}
# -> {"id", "saved": true}
#
# Saves one log event (and its AI analysis, if there is one) to the knowledge base, so it can be
# found again later by meaning in the "Ask saved logs" tab (functions/ask_logs).
#
#   1. Builds one text from the log event and the analysis.
#   2. Turns that text into a vector (a list of 1024 numbers): by default from its words, with plain
#      Python (EMBEDDINGS="words", see word_vector); or with Amazon Titan Text Embeddings V2 in
#      Bedrock (EMBEDDINGS="titan"). Texts that share words (or meaning, with Titan) get vectors
#      that are close to each other. Claude's analysis adds the words a plain log line lacks.
#   3. Stores the vector in an Amazon S3 Vectors index, with the original text as metadata.
#
# Saving the same log event again overwrites it (its id is a hash of group + time + message).
# Cost: free with "words" (only the S3 Vectors storage, cents per month); with Titan, well under $0.0001.
import base64
import hashlib
import json
import logging
import math
import os
import re
from collections import Counter
import time

import boto3
from botocore.exceptions import BotoCoreError, ClientError

logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Set by terraform/knowledge.tf.
VECTOR_BUCKET = os.environ.get("VECTOR_BUCKET", "")
VECTOR_INDEX = os.environ.get("VECTOR_INDEX", "saved-logs")
DIMENSIONS = 1024  # must match the index in terraform/knowledge.tf
# How text becomes a vector (set in terraform/knowledge.tf):
#   "words" - plain Python, see word_vector(). Free, no AI service needed.
#   "titan" - Amazon Titan Text Embeddings V2 in Bedrock: matches by meaning, but needs Bedrock access.
# Both Lambdas must use the same one, and vectors saved one way can't be searched the other way.
EMBEDDINGS = os.environ.get("EMBEDDINGS", "words")
EMBEDDING_MODEL = "amazon.titan-embed-text-v2:0"
# Bedrock region for Titan; usually the app's region (bedrock_region in terraform/knowledge.tf).
BEDROCK_REGION = os.environ.get("BEDROCK_REGION") or None  # None = the Lambda's own region

MAX_MESSAGE_CHARS = 6000  # S3 Vectors allows 40 KB of metadata per vector
MAX_ANALYSIS_CHARS = 4000
MAX_FILTERABLE_CHARS = 300  # filterable metadata is limited to 2 KB per vector

bedrock = boto3.client("bedrock-runtime", region_name=BEDROCK_REGION)
s3vectors = boto3.client("s3vectors")


def respond(status, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }


def read_body(event):
    body = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode("utf-8")
    return json.loads(body)


def shorten(text, limit):
    return text if len(text) <= limit else text[:limit] + " …[cut]"


def analysis_text(analysis):
    """The AI analysis as plain text, e.g. 'Summary: ...\\nRoot cause: ...\\nFix:\\n1. ...'."""
    if not isinstance(analysis, dict):
        return ""
    parts = []
    if analysis.get("summary"):
        parts.append(f"Summary: {analysis['summary']}")
    if analysis.get("errorType"):
        parts.append(f"Error type: {analysis['errorType']}")
    if analysis.get("rootCause"):
        parts.append(f"Root cause: {analysis['rootCause']}")
    steps = [str(step) for step in analysis.get("solution") or []]
    if steps:
        parts.append("Fix:\n" + "\n".join(f"{i}. {step}" for i, step in enumerate(steps, 1)))
    if analysis.get("codeFix"):
        parts.append(f"Code fix:\n{analysis['codeFix']}")
    return shorten("\n".join(parts), MAX_ANALYSIS_CHARS)


# ---- Text -> vector. Keep this block identical in save_logs_for_future_analysis and ask_logs
# (tests/test_knowledge_base.py checks it): a question only finds logs embedded the same way.
STOPWORDS = frozenset(
    "a an and are as at be been but by can did do does for from had has have how i if in is it its "
    "me my no not of on or our so than that the their there these this to was we were what when where "
    "which who why will with you your".split()
)


def words(text):
    """The words of a text, lower case. Identifiers are also split into their parts, so
    'ZeroDivisionError' gives zerodivisionerror, zero, division, error; 'order_average' gives
    order_average, order, average. Plural 's' is dropped ('orders' -> 'order')."""
    found = []
    for token in re.findall(r"[A-Za-z][A-Za-z0-9_]*", text):
        parts = [p for p in re.split(r"_+|(?<=[a-z0-9])(?=[A-Z])", token) if p]
        for word in [token] + (parts if len(parts) > 1 else []):
            word = word.lower()
            if len(word) > 4 and word.endswith("s") and not word.endswith("ss"):
                word = word[:-1]
            if len(word) > 1 and word not in STOPWORDS:
                found.append(word)
    return found


def word_vector(text):
    """Text -> DIMENSIONS numbers, no AI: each word is hashed to one position (a "hashing
    vectoriser"). Texts that share words get similar vectors, so S3 Vectors finds them."""
    vector = [0.0] * DIMENSIONS
    for word, count in Counter(words(text) or ["(empty)"]).items():
        h = int.from_bytes(hashlib.md5(word.encode()).digest()[:8], "big")  # same on every machine
        sign = 1.0 if (h >> 40) & 1 else -1.0  # random signs keep collisions from adding up
        vector[h % DIMENSIONS] += sign * (1.0 + math.log(count))  # repeats count, but less and less
    norm = math.sqrt(sum(x * x for x in vector))
    if norm == 0:  # every word cancelled out (very unlikely); S3 Vectors rejects all-zero vectors
        vector[0], norm = 1.0, 1.0
    return [x / norm for x in vector]


def titan_vector(text):
    response = bedrock.invoke_model(
        modelId=EMBEDDING_MODEL,
        body=json.dumps({"inputText": text, "dimensions": DIMENSIONS, "normalize": True}),
    )
    return json.loads(response["body"].read())["embedding"]


def embed(text):
    """Text -> vector of DIMENSIONS numbers (normalised, for cosine distance)."""
    return titan_vector(text) if EMBEDDINGS == "titan" else word_vector(text)
# ---- end of the shared block


def aws_error_message(error):
    """A short, useful message for a failed Bedrock or S3 Vectors call."""
    code = error.response.get("Error", {}).get("Code", "")
    text = error.response.get("Error", {}).get("Message", str(error))
    if error.operation_name == "InvokeModel":
        return (f"The embedding model could not be used in {bedrock.meta.region_name}: {text}. "
                "Check BEDROCK_REGION (terraform/knowledge.tf) and Bedrock model access.")
    if code in ("NotFoundException", "ResourceNotFoundException"):
        return f"The vector index {VECTOR_BUCKET}/{VECTOR_INDEX} was not found: run terraform apply. ({text})"
    return f"{error.operation_name} failed: {text}"


def lambda_handler(event, context):
    try:
        request = read_body(event)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return respond(400, {"error": "The request body must be JSON"})

    log_group = request.get("logGroup")
    message = request.get("message")
    if not log_group or not message:
        return respond(400, {"error": "logGroup and message are required"})
    if not VECTOR_BUCKET:
        return respond(500, {"error": "VECTOR_BUCKET is not set (see terraform/knowledge.tf)"})

    try:
        timestamp = int(request.get("timestamp") or 0)
    except (TypeError, ValueError):
        return respond(400, {"error": "timestamp must be a number (milliseconds)"})

    analysis = request.get("analysis") if isinstance(request.get("analysis"), dict) else {}
    message = shorten(message.rstrip(), MAX_MESSAGE_CHARS)
    explained = analysis_text(analysis)

    # What gets embedded: the event plus what the AI said about it, so a question such as
    # "why did the order average fail?" also finds events whose log line never says "order average".
    text = f"Log group: {log_group}\nLog event:\n{message}"
    if explained:
        text += f"\n\nAnalysis:\n{explained}"

    vector_id = hashlib.sha256(f"{log_group}\n{timestamp}\n{message}".encode()).hexdigest()
    metadata = {
        # filterable: can be used in a query filter
        "logGroup": shorten(log_group, MAX_FILTERABLE_CHARS),
        "timestamp": timestamp,
        "savedAt": int(time.time() * 1000),
        "severity": str(analysis.get("severity") or "unknown")[:20],
        "errorType": shorten(str(analysis.get("errorType") or ""), MAX_FILTERABLE_CHARS),
        # non-filterable (declared in terraform/knowledge.tf): only returned with results
        "logStream": shorten(str(request.get("logStream") or ""), 512),
        "message": message,
        "analysis": explained,
    }

    try:
        vector = embed(text)
        s3vectors.put_vectors(
            vectorBucketName=VECTOR_BUCKET,
            indexName=VECTOR_INDEX,
            vectors=[{"key": vector_id, "data": {"float32": vector}, "metadata": metadata}],
        )
    except ClientError as error:
        logger.exception("Saving failed")
        return respond(502, {"error": aws_error_message(error)})
    except BotoCoreError as error:
        logger.exception("Saving failed")
        return respond(502, {"error": f"Could not reach AWS: {error}"})
    logger.info("Saved log event %s from %s (analysis: %s)", vector_id[:12], log_group, bool(explained))
    return respond(200, {"id": vector_id, "saved": True})
