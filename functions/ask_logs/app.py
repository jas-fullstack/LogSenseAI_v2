# POST /ask-logs   body: {"question": "Why did orders fail?", "logGroup": "/aws/lambda/..." (optional), "topK": 5}
# -> {"answer", "aiError", "matches": [{id, score, logGroup, timestamp, logStream, severity, errorType, message, analysis}]}
#
# Answers a question from the log events saved with "Save to knowledge base" (functions/save_logs_for_future_analysis):
#   1. Claude Haiku 5.5 adds the words a matching log line would contain: logs are terse, questions aren't
#      ("why did checkout crash?" -> "ZeroDivisionError exception error order ..."). Skipped with EMBEDDINGS=titan,
#      which already matches by meaning.
#   2. Turns question + words into a vector the same way saved events were (EMBEDDINGS, see below).
#   3. Asks Amazon S3 Vectors for the closest saved log events.
#   4. Sends those events to Claude Haiku 5.5, which answers using only them and cites them as [1], [2], ...
#
# If a Claude step fails (for example the API key is not set up), the matching logs are still returned.
# Cost: about $0.0006 per question (two small Haiku calls), plus a tiny S3 Vectors query cost.
import base64
import hashlib
import json
import logging
import math
import os
import re
from collections import Counter

import anthropic
import boto3
from botocore.exceptions import BotoCoreError, ClientError

logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Set by terraform/knowledge.tf.
VECTOR_BUCKET = os.environ.get("VECTOR_BUCKET", "")
VECTOR_INDEX = os.environ.get("VECTOR_INDEX", "saved-logs")
KEY_PARAMETER = os.environ.get("ANTHROPIC_KEY_PARAMETER", "/logsenseai/anthropic-api-key")
DIMENSIONS = 1024  # must match the index in terraform/knowledge.tf
# How text becomes a vector (set in terraform/knowledge.tf):
#   "words" - plain Python, see word_vector(). Free, no AI service needed.
#   "titan" - Amazon Titan Text Embeddings V2 in Bedrock: matches by meaning, but needs Bedrock access.
# Both Lambdas must use the same one, and vectors saved one way can't be searched the other way.
EMBEDDINGS = os.environ.get("EMBEDDINGS", "words")
EMBEDDING_MODEL = "amazon.titan-embed-text-v2:0"
# Bedrock region for Titan; usually the app's region (bedrock_region in terraform/knowledge.tf).
BEDROCK_REGION = os.environ.get("BEDROCK_REGION") or None  # None = the Lambda's own region

MODEL = "claude-haiku-5-5"
MAX_OUTPUT_TOKENS = 800
MAX_QUESTION_CHARS = 1000
# Word vectors match less precisely than Titan, so fetch more saved events and let Claude pick.
DEFAULT_TOP_K = 5 if EMBEDDINGS == "titan" else 10
MAX_TOP_K = 15
MAX_KEYWORDS_TOKENS = 150
MAX_RECORD_CHARS = 1100  # each saved log sent to the AI
MAX_PROMPT_CHARS = 12000

bedrock = boto3.client("bedrock-runtime", region_name=BEDROCK_REGION)
s3vectors = boto3.client("s3vectors")
ssm = boto3.client("ssm")

SYSTEM_PROMPT = """You answer questions about application logs that an engineer saved earlier.
You are given numbered saved log records, each with the log event and, when available, an earlier AI analysis.
Answer only from these records. Cite the records you use as [1], [2], ...
If the records do not answer the question, say so plainly and suggest what to look for in the logs.
Be brief and practical: a short paragraph or a few bullet points."""

KEYWORDS_PROMPT = """You help search application logs. Given a question, list the words that log lines and
error analyses about it would likely contain: exception class names, error words, function or service
names, AWS terms, HTTP status codes. Only words, separated by spaces, at most 25. No sentences."""

_claude = None  # created on first use, then reused while this Lambda instance stays warm


def claude():
    global _claude
    if _claude is None:
        api_key = ssm.get_parameter(Name=KEY_PARAMETER, WithDecryption=True)["Parameter"]["Value"].strip()
        _claude = anthropic.Anthropic(api_key=api_key, timeout=20.0, max_retries=1)
    return _claude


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


def log_words(question):
    """Claude's guess at the words a log line about this question contains ("" if it can't help)."""
    try:
        response = claude().messages.create(
            model=MODEL,
            max_tokens=MAX_KEYWORDS_TOKENS,
            system=KEYWORDS_PROMPT,
            messages=[{"role": "user", "content": question}],
            thinking={"type": "disabled"},  # a word list needs no reasoning: faster and cheaper
            output_config={"effort": "low"},
        )
    except (anthropic.APIError, ClientError) as error:  # ClientError: the key is missing in SSM
        logger.warning("No search words from Claude, searching with the question only: %s", error)
        return ""
    if response.stop_reason == "refusal":
        return ""
    text = " ".join(block.text for block in response.content if block.type == "text")
    logger.info("Search words: %s", text[:300])
    return text[:1000]


def search(question, top_k, log_group=None):
    """The saved log events closest to the question, best first."""
    query_text = question if EMBEDDINGS == "titan" else f"{question}\n{log_words(question)}"
    query = {
        "vectorBucketName": VECTOR_BUCKET,
        "indexName": VECTOR_INDEX,
        "queryVector": {"float32": embed(query_text)},
        "topK": top_k,
        "returnMetadata": True,
        "returnDistance": True,
    }
    if log_group:
        query["filter"] = {"logGroup": {"$eq": log_group}}

    matches = []
    for v in s3vectors.query_vectors(**query)["vectors"]:
        meta = v.get("metadata") or {}
        matches.append({
            "id": v["key"],
            # cosine distance: 0 = same, 1 = unrelated, 2 = opposite. Shown as a 0..1 similarity.
            "score": round(max(0.0, 1 - v.get("distance", 1)), 3),
            "logGroup": meta.get("logGroup", ""),
            "timestamp": meta.get("timestamp"),
            "logStream": meta.get("logStream", ""),
            "severity": meta.get("severity", "unknown"),
            "errorType": meta.get("errorType", ""),
            "message": meta.get("message", ""),
            "analysis": meta.get("analysis", ""),
        })
    return matches


def build_prompt(question, matches):
    records = []
    for i, m in enumerate(matches, 1):
        record = f"[{i}] log group: {m['logGroup']}, timestamp (ms): {m['timestamp']}, severity: {m['severity']}\n"
        record += f"Log event:\n{m['message']}\n"
        if m["analysis"]:
            record += f"Earlier analysis:\n{m['analysis']}\n"
        records.append(shorten(record, MAX_RECORD_CHARS))
    prompt = "<saved_logs>\n" + "\n".join(records) + "</saved_logs>\n\n"
    return shorten(prompt, MAX_PROMPT_CHARS - len(question) - 30) + f"<question>\n{question}\n</question>"


def answer(question, matches):
    """(answer, None) or (None, error message for the user)."""
    try:
        client = claude()
    except ssm.exceptions.ParameterNotFound:
        return None, f"The Anthropic API key is not set up yet: store it in the SSM parameter {KEY_PARAMETER} (see README)."

    try:
        response = client.messages.create(
            model=MODEL,
            max_tokens=MAX_OUTPUT_TOKENS,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": build_prompt(question, matches)}],
            output_config={"effort": "low"},  # least thinking: fastest and cheapest
        )
    except anthropic.AuthenticationError:
        logger.exception("Anthropic rejected the API key")
        return None, f"The AI service rejected the API key. Check the SSM parameter {KEY_PARAMETER}."
    except anthropic.RateLimitError:
        logger.exception("Anthropic rate limit")
        return None, "The AI service is busy. Try again in a minute."
    except anthropic.APIStatusError as error:
        logger.exception("Anthropic API error %s", error.status_code)
        return None, f"The AI service returned an error ({error.status_code})."
    except anthropic.APIConnectionError:
        logger.exception("Could not reach Anthropic")
        return None, "Could not reach the AI service. Try again."

    if response.stop_reason == "refusal":
        return None, "The AI declined to answer this question."

    text = "".join(block.text for block in response.content if block.type == "text").strip()
    usage = response.usage
    cost = usage.input_tokens * 0.10 / 1_000_000 + usage.output_tokens * 0.50 / 1_000_000
    logger.info("Answered: input_tokens=%s, output_tokens=%s, cost=$%.5f", usage.input_tokens, usage.output_tokens, cost)
    return text, None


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

    question = str(request.get("question") or "").strip()
    if not question:
        return respond(400, {"error": "question is required"})
    question = shorten(question, MAX_QUESTION_CHARS)
    if not VECTOR_BUCKET:
        return respond(500, {"error": "VECTOR_BUCKET is not set (see terraform/knowledge.tf)"})

    try:
        top_k = min(max(int(request.get("topK") or DEFAULT_TOP_K), 1), MAX_TOP_K)
    except (TypeError, ValueError):
        return respond(400, {"error": "topK must be a number"})

    try:
        matches = search(question, top_k, request.get("logGroup") or None)
    except ClientError as error:
        logger.exception("Search failed")
        return respond(502, {"error": aws_error_message(error)})
    except BotoCoreError as error:
        logger.exception("Search failed")
        return respond(502, {"error": f"Could not reach AWS: {error}"})
    logger.info("Question matched %d saved log events", len(matches))

    if not matches:
        return respond(200, {
            "answer": "No saved logs found yet. Open a log event, click \"Analyze with AI\" and then "
                      "\"Save to knowledge base\" to add it.",
            "aiError": None,
            "matches": [],
        })

    text, ai_error = answer(question, matches)
    return respond(200, {"answer": text, "aiError": ai_error, "matches": matches})
