# POST /analyze   body: {"logGroup": "/aws/lambda/...", "timestamp": 1734567890123, "message": "..."}
# -> {"summary", "severity", "errorType", "rootCause", "solution": [...], "codeFix", "codeSnippet", "cached"}
#
# 1. Reads log lines from the same log group around the event (more context for the AI).
# 2. If the log comes from a Lambda and has a Python traceback, downloads that Lambda's code
#    and cuts out the lines around the error.
# 3. Sends everything to Claude Haiku 5.5, which returns its analysis as JSON.
#
# Cost controls (Haiku 5.5: $0.10 per million input tokens, $0.50 per million output tokens):
#   - input is cut to MAX_PROMPT_CHARS (about 3,000 tokens)  -> at most ~$0.0003
#   - the answer is capped at MAX_OUTPUT_TOKENS              -> at most ~$0.00075
#   - the same log event is analysed only once per warm Lambda instance (cache)
#   => worst case about $0.001 per analysis, roughly 1,000 analyses per $1.
import base64
import hashlib
import io
import json
import logging
import os
import re
import urllib.request
import zipfile

import anthropic
import boto3

logger = logging.getLogger()
logger.setLevel(logging.INFO)

MODEL = "claude-haiku-5-5"  # the smallest, cheapest Claude model
MAX_OUTPUT_TOKENS = 1500
MAX_EVENT_CHARS = 4000  # the log event itself
MAX_CONTEXT_LINES = 30  # nearby log lines
MAX_LINE_CHARS = 300  # each nearby line
MAX_PROMPT_CHARS = 12000  # everything together (about 3,000 tokens)

# The API key is an encrypted SSM parameter (free). See README "AI log analysis".
KEY_PARAMETER = os.environ.get("ANTHROPIC_KEY_PARAMETER", "/logsenseai/anthropic-api-key")

logs = boto3.client("logs")
lambda_client = boto3.client("lambda")
ssm = boto3.client("ssm")

SYSTEM_PROMPT = """You are a senior software engineer who analyses application logs from AWS.
For the log event you are given:
- summarise what went wrong in one or two sentences,
- find the most likely root cause, using the nearby log lines and the source code when provided,
- give at most 5 concrete, ordered steps to fix it,
- if source code is provided and a code change would fix it, put only the corrected lines in codeFix;
  otherwise set codeFix to an empty string.
If the event is not an error, say so and set severity to "low". Be brief and practical."""

# The JSON shape Claude must answer with (structured outputs guarantee it matches).
ANALYSIS_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "severity": {"type": "string", "enum": ["low", "medium", "high", "critical"]},
        "errorType": {"type": "string"},
        "rootCause": {"type": "string"},
        "solution": {"type": "array", "items": {"type": "string"}},
        "codeFix": {"type": "string"},
    },
    "required": ["summary", "severity", "errorType", "rootCause", "solution", "codeFix"],
    "additionalProperties": False,
}

# A traceback line inside a Lambda: File "/var/task/app.py", line 45, in lambda_handler
TRACEBACK_LINE = re.compile(r'File "/var/task/([^"]+)", line (\d+)')

_claude = None  # created on first use, then reused while this Lambda instance stays warm
_cache = {}  # hash of (log group, message) -> analysis; repeat clicks cost nothing


def claude():
    global _claude
    if _claude is None:
        api_key = ssm.get_parameter(Name=KEY_PARAMETER, WithDecryption=True)["Parameter"]["Value"].strip()
        # Stay well inside API Gateway's 30-second limit.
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


def mask(text):
    """Hide e-mail addresses, IP addresses and long secret-looking strings before sending to the AI."""
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "<email>", text)
    text = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "<ip>", text)
    text = re.sub(r"\b(?:sk|pk|key|token|secret)[-_][A-Za-z0-9_-]{16,}\b", "<secret>", text, flags=re.IGNORECASE)
    return text


def nearby_lines(log_group, timestamp):
    """Log lines from one minute before to one minute after the event."""
    events = logs.filter_log_events(
        logGroupName=log_group,
        startTime=timestamp - 60_000,
        endTime=timestamp + 60_000,
        limit=MAX_CONTEXT_LINES,
    )["events"]
    return [shorten(e["message"].rstrip(), MAX_LINE_CHARS) for e in events]


def source_snippets(log_group, text):
    """For Lambda logs with a traceback: the code around each line the traceback mentions."""
    if not log_group.startswith("/aws/lambda/"):
        return ""
    places = list(dict.fromkeys(TRACEBACK_LINE.findall(text)))  # unique, in order
    if not places:
        return ""

    function_name = log_group.removeprefix("/aws/lambda/")
    try:
        # get_function returns a short-lived download link for the deployed code (a zip).
        url = lambda_client.get_function(FunctionName=function_name)["Code"]["Location"]
        with urllib.request.urlopen(url, timeout=5) as response:
            code_zip = zipfile.ZipFile(io.BytesIO(response.read()))
    except Exception:
        logger.warning("Could not download the code of %s", function_name, exc_info=True)
        return ""

    parts = []
    for path, line in places[:2]:
        try:
            lines = code_zip.read(path).decode("utf-8", "replace").splitlines()
        except KeyError:
            continue  # file not in the zip
        n = int(line)
        start, end = max(1, n - 12), min(len(lines), n + 12)
        numbered = "\n".join(f"{i:4}{'>' if i == n else ' '} {lines[i - 1]}" for i in range(start, end + 1))
        parts.append(f"--- {path} (error at line {n}) ---\n{numbered}")
    return "\n\n".join(parts)


def build_prompt(log_group, message, context_lines, code):
    prompt = f"Log group: {log_group}\n\n<log_event>\n{shorten(message, MAX_EVENT_CHARS)}\n</log_event>\n"
    if code:
        prompt += f"\n<source_code>\n{code}\n</source_code>\n"
    if context_lines:
        prompt += "\n<nearby_log_lines>\n" + "\n".join(context_lines) + "\n</nearby_log_lines>\n"
    return shorten(mask(prompt), MAX_PROMPT_CHARS)


def lambda_handler(event, context):
    try:
        request = read_body(event)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return respond(400, {"error": "The request body must be JSON"})

    log_group = request.get("logGroup")
    message = request.get("message")
    timestamp = request.get("timestamp")
    if not log_group or not message:
        return respond(400, {"error": "logGroup and message are required"})

    cache_key = hashlib.sha256(f"{log_group}\n{message}".encode()).hexdigest()
    if cache_key in _cache:
        logger.info("Analysis served from cache (no AI cost)")
        return respond(200, {**_cache[cache_key], "cached": True})

    context_lines = nearby_lines(log_group, int(timestamp)) if timestamp else []
    code = source_snippets(log_group, "\n".join([message, *context_lines]))
    logger.info("Analysing %s: %d nearby lines, code snippet: %s", log_group, len(context_lines), bool(code))

    try:
        client = claude()
    except ssm.exceptions.ParameterNotFound:
        return respond(503, {"error": f"The Anthropic API key is not set up yet: store it in the SSM parameter {KEY_PARAMETER} (see README)."})

    try:
        response = client.messages.create(
            model=MODEL,
            max_tokens=MAX_OUTPUT_TOKENS,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": build_prompt(log_group, message, context_lines, code)}],
            output_config={
                "effort": "low",  # least thinking: fastest and cheapest
                "format": {"type": "json_schema", "schema": ANALYSIS_SCHEMA},
            },
        )
    except anthropic.AuthenticationError:
        logger.exception("Anthropic rejected the API key")
        return respond(502, {"error": f"The AI service rejected the API key. Check the SSM parameter {KEY_PARAMETER}."})
    except anthropic.RateLimitError:
        logger.exception("Anthropic rate limit")
        return respond(429, {"error": "The AI service is busy. Try again in a minute."})
    except anthropic.APIStatusError as error:
        logger.exception("Anthropic API error %s", error.status_code)
        return respond(502, {"error": f"The AI service returned an error ({error.status_code})."})
    except anthropic.APIConnectionError:
        logger.exception("Could not reach Anthropic")
        return respond(504, {"error": "Could not reach the AI service. Try again."})

    if response.stop_reason == "refusal":
        return respond(422, {"error": "The AI declined to analyse this log event."})
    if response.stop_reason == "max_tokens":
        return respond(502, {"error": "The AI's answer was too long. Try again."})

    text = next(block.text for block in response.content if block.type == "text")
    analysis = json.loads(text)
    analysis["codeSnippet"] = code
    _cache[cache_key] = analysis

    usage = response.usage
    cost = usage.input_tokens * 0.10 / 1_000_000 + usage.output_tokens * 0.50 / 1_000_000
    logger.info(
        "Analysis done: severity=%s, input_tokens=%s, output_tokens=%s, cost=$%.5f",
        analysis["severity"], usage.input_tokens, usage.output_tokens, cost,
    )
    return respond(200, {**analysis, "cached": False})
