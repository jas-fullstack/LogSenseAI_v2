import inspect
import json
import math
from types import SimpleNamespace

import pytest

import ask_logs.app as ask
import save_logs_for_future_analysis.app as save
from botocore.exceptions import ClientError

LOG = "[ERROR] ZeroDivisionError: division by zero in order_average (orders=0)"
ANALYSIS = {
    "summary": "order_average divided by the number of orders, which was zero.",
    "severity": "high",
    "errorType": "ZeroDivisionError",
    "rootCause": "No check for an empty order list.",
    "solution": ["Return 0 when there are no orders."],
    "codeFix": "return total / count if count else 0",
}


class FakeVectors:
    """A stand-in for S3 Vectors: keeps vectors in memory, finds the closest by cosine distance."""

    def __init__(self):
        self.stored = {}

    def put_vectors(self, vectorBucketName, indexName, vectors):
        for v in vectors:
            self.stored[v["key"]] = v

    def query_vectors(self, queryVector, topK, filter=None, **kwargs):
        q = queryVector["float32"]
        found = []
        for v in self.stored.values():
            if filter and v["metadata"]["logGroup"] != filter["logGroup"]["$eq"]:
                continue
            distance = 1 - sum(a * b for a, b in zip(q, v["data"]["float32"]))
            found.append({"key": v["key"], "distance": distance, "metadata": v["metadata"]})
        return {"vectors": sorted(found, key=lambda v: v["distance"])[:topK]}


class FakeClaude:
    """Answers the search-words call and the answer call with fixed text."""

    def __init__(self, words="ZeroDivisionError division error order", answer="Orders was 0 [1]."):
        self.calls = []
        self.words, self.answer = words, answer
        self.messages = SimpleNamespace(create=self.create)

    def create(self, **kwargs):
        self.calls.append(kwargs)
        text = self.words if kwargs["system"] == ask.KEYWORDS_PROMPT else self.answer
        return SimpleNamespace(
            stop_reason="end_turn",
            content=[SimpleNamespace(type="text", text=text)],
            usage=SimpleNamespace(input_tokens=100, output_tokens=20),
        )


@pytest.fixture(autouse=True)
def fake_aws(monkeypatch):
    vectors = FakeVectors()
    for module in (save, ask):
        monkeypatch.setattr(module, "s3vectors", vectors)
        monkeypatch.setattr(module, "VECTOR_BUCKET", "test-bucket")
        monkeypatch.setattr(module, "EMBEDDINGS", "words")
    return vectors


@pytest.fixture
def claude(monkeypatch):
    fake = FakeClaude()
    monkeypatch.setattr(ask, "claude", lambda: fake)
    return fake


def post(module, body):
    response = module.lambda_handler({"body": json.dumps(body)}, None)
    return response["statusCode"], json.loads(response["body"])


def save_event(group="/aws/lambda/orders", message=LOG, analysis=ANALYSIS, timestamp=1765000000000):
    return post(save, {"logGroup": group, "timestamp": timestamp, "message": message, "analysis": analysis})


# ---- the word vectors


def test_both_lambdas_embed_text_the_same_way():
    # A question only finds saved logs if both functions turn text into vectors identically.
    assert save.STOPWORDS == ask.STOPWORDS
    for name in ("words", "word_vector", "embed"):
        assert inspect.getsource(getattr(save, name)) == inspect.getsource(getattr(ask, name)), name
    assert save.word_vector(LOG) == ask.word_vector(LOG)


def test_words_split_identifiers_and_drop_noise():
    found = save.words("ZeroDivisionError in order_average: the orders were 0")
    assert {"zerodivisionerror", "zero", "division", "error", "order_average", "order", "average"} <= set(found)
    assert "the" not in found and "0" not in found


def test_word_vector_is_normalised_and_the_right_size():
    v = save.word_vector(LOG)
    assert len(v) == save.DIMENSIONS
    assert math.isclose(math.sqrt(sum(x * x for x in v)), 1.0)
    assert any(save.word_vector(""))  # never all zeros: S3 Vectors rejects that


def test_related_texts_are_closer_than_unrelated_ones():
    def similarity(a, b):
        return sum(x * y for x, y in zip(save.word_vector(a), save.word_vector(b)))

    question = "why did the order average fail with a division error?"
    assert similarity(question, LOG) > similarity(question, "INFO user signed in from Sydney") + 0.2


# ---- POST /save-logs


def test_save_stores_the_event_and_its_analysis(fake_aws):
    status, body = save_event()
    assert status == 200 and body["saved"] is True
    stored = fake_aws.stored[body["id"]]
    assert stored["metadata"]["logGroup"] == "/aws/lambda/orders"
    assert stored["metadata"]["severity"] == "high"
    assert "Root cause: No check" in stored["metadata"]["analysis"]
    assert len(stored["data"]["float32"]) == save.DIMENSIONS


def test_saving_the_same_event_twice_keeps_one_copy(fake_aws):
    save_event()
    save_event()
    assert len(fake_aws.stored) == 1


def test_save_without_analysis_works(fake_aws):
    status, _ = save_event(analysis=None)
    assert status == 200
    assert next(iter(fake_aws.stored.values()))["metadata"]["severity"] == "unknown"


def test_save_rejects_missing_fields():
    assert post(save, {"message": "x"})[0] == 400
    assert save.lambda_handler({"body": "not json"}, None)["statusCode"] == 400


def test_save_reports_aws_errors_as_json(monkeypatch):
    def fail(**kwargs):
        raise ClientError({"Error": {"Code": "NotFoundException", "Message": "no index"}}, "PutVectors")

    monkeypatch.setattr(save.s3vectors, "put_vectors", fail)
    status, body = save_event()
    assert status == 502 and "terraform apply" in body["error"]


# ---- POST /ask-logs


def test_ask_finds_the_saved_event_and_answers(claude):
    save_event()
    save_event(group="/aws/lambda/auth", message="INFO user signed in", analysis=None, timestamp=1)
    status, body = post(ask, {"question": "Why did checkout crash?"})
    assert status == 200
    assert body["answer"] == "Orders was 0 [1]." and body["aiError"] is None
    assert body["matches"][0]["logGroup"] == "/aws/lambda/orders"  # best match first
    # Claude's search words were added to the question, and the answer prompt holds the saved event
    assert claude.calls[0]["system"] == ask.KEYWORDS_PROMPT
    assert "ZeroDivisionError" in claude.calls[1]["messages"][0]["content"]


def test_ask_can_search_one_log_group(claude):
    save_event()
    save_event(group="/aws/lambda/auth", message="ERROR login failed", analysis=None)
    _, body = post(ask, {"question": "errors", "logGroup": "/aws/lambda/auth"})
    assert [m["logGroup"] for m in body["matches"]] == ["/aws/lambda/auth"]


def test_ask_with_nothing_saved_says_so(claude):
    status, body = post(ask, {"question": "anything?"})
    assert status == 200 and body["matches"] == [] and "No saved logs" in body["answer"]


def test_ask_still_returns_matches_without_an_api_key(monkeypatch):
    def no_key():
        raise ask.ssm.exceptions.ParameterNotFound({"Error": {"Code": "ParameterNotFound"}}, "GetParameter")

    monkeypatch.setattr(ask, "claude", no_key)
    save_event()
    status, body = post(ask, {"question": "division by zero"})
    assert status == 200
    assert body["answer"] is None and "API key is not set up" in body["aiError"]
    assert len(body["matches"]) == 1


def test_ask_rejects_bad_input():
    assert post(ask, {})[0] == 400
    assert post(ask, {"question": "x", "topK": "many"})[0] == 400
