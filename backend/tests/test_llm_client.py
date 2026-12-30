import pytest
from pydantic import BaseModel
from llm.client import LLMClient
from llm.json_utils import extract_json


class _Shape(BaseModel):
    name: str
    count: int


class _FakeMessage:
    def __init__(self, text):
        self.content = [type("Block", (), {"text": text})()]


class _FakeClient:
    def __init__(self, text):
        self._text = text
        self.calls = []

    @property
    def messages(self):
        outer = self

        class _M:
            def create(self, **kwargs):
                outer.calls.append(kwargs)
                return _FakeMessage(outer._text)
        return _M()


class _SequenceClient:
    """Returns a different text for each successive call — to exercise retry."""

    def __init__(self, texts):
        self._texts = list(texts)
        self.calls = []

    @property
    def messages(self):
        outer = self

        class _M:
            def create(self, **kwargs):
                idx = len(outer.calls)
                outer.calls.append(kwargs)
                text = outer._texts[min(idx, len(outer._texts) - 1)]
                return _FakeMessage(text)
        return _M()


def test_extract_json_handles_fenced_block():
    raw = 'here you go:\n```json\n{"a": 1}\n```\nthanks'
    assert extract_json(raw) == {"a": 1}


def test_extract_json_ignores_trailing_prose_after_object():
    # The exact production crash: valid object followed by an explanation line.
    raw = '{"action": "advance", "note": "ok"}\n\nI advanced because the answer was complete.'
    assert extract_json(raw) == {"action": "advance", "note": "ok"}


def test_extract_json_ignores_trailing_prose_containing_braces():
    # Trailing prose that itself contains braces — defeats first{..last} slicing.
    raw = '{"action": "advance"}\n\nThe candidate said {this} and {that}.'
    assert extract_json(raw) == {"action": "advance"}


def test_extract_json_takes_first_of_two_objects():
    # Model occasionally emits the object twice / adds a second object.
    raw = '{"action": "follow_up"}\n{"action": "advance"}'
    assert extract_json(raw) == {"action": "follow_up"}


def test_extract_json_handles_leading_prose_before_object():
    raw = 'Sure, here is the decision:\n{"action": "complete"}'
    assert extract_json(raw) == {"action": "complete"}


def test_extract_json_handles_array_with_trailing_data():
    raw = '[1, 2, 3]\nthat is the list'
    assert extract_json(raw) == [1, 2, 3]


def test_extract_json_raises_on_no_json():
    with pytest.raises(ValueError):
        extract_json("there is no json here at all")


def test_structured_validates_into_schema():
    fake = _FakeClient('{"name": "widget", "count": 3}')
    client = LLMClient(client=fake)
    result = client.structured(
        agent="test", model="m", system="s", user="u", schema=_Shape,
    )
    assert result.name == "widget" and result.count == 3
    assert fake.calls[0]["model"] == "m"


def test_structured_retries_on_unparseable_first_response():
    # First response is garbage, second is valid — structured() should retry
    # and succeed rather than crashing the session.
    fake = _SequenceClient([
        "I cannot answer that.",              # unparseable -> triggers retry
        '{"name": "widget", "count": 7}',     # valid on retry
    ])
    client = LLMClient(client=fake)
    result = client.structured(
        agent="test", model="m", system="s", user="u", schema=_Shape)
    assert result.name == "widget" and result.count == 7
    assert len(fake.calls) == 2


def test_structured_retries_on_schema_validation_failure():
    # First response is valid JSON but wrong shape; second is correct.
    fake = _SequenceClient([
        '{"wrong": "field"}',                 # valid JSON, fails schema
        '{"name": "gadget", "count": 2}',     # valid on retry
    ])
    client = LLMClient(client=fake)
    result = client.structured(
        agent="test", model="m", system="s", user="u", schema=_Shape)
    assert result.name == "gadget" and result.count == 2
    assert len(fake.calls) == 2


def test_structured_raises_after_exhausting_retries():
    fake = _SequenceClient(["nonsense", "still nonsense", "more nonsense", "nope"])
    client = LLMClient(client=fake)
    with pytest.raises(Exception):
        client.structured(
            agent="test", model="m", system="s", user="u", schema=_Shape, max_retries=2)
    # 1 initial attempt + 2 retries = 3 calls
    assert len(fake.calls) == 3


def test_structured_sends_temperature_zero_by_default():
    fake = _FakeClient('{"name": "widget", "count": 3}')
    LLMClient(client=fake).structured(agent="test", model="m", system="s", user="u", schema=_Shape)
    # Sent in the request body: the installed SDK's create() has no `temperature` parameter.
    assert fake.calls[0]["extra_body"] == {"temperature": 0.0}


def test_structured_sends_explicit_temperature():
    fake = _FakeClient('{"name": "widget", "count": 3}')
    LLMClient(client=fake).structured(
        agent="test", model="m", system="s", user="u", schema=_Shape, temperature=0.3)
    assert fake.calls[0]["extra_body"] == {"temperature": 0.3}


def test_every_argument_we_send_is_accepted_by_the_real_sdk():
    # Guard against SDK drift: fakes accept any kwargs, so check our call against the
    # signature of the installed anthropic SDK's Messages.create. (A `temperature=`
    # kwarg once slipped through every fake and failed every real call.)
    import inspect
    from anthropic.resources.messages import Messages

    fake = _FakeClient('{"name": "widget", "count": 3}')
    LLMClient(client=fake).structured(
        agent="test", model="m", system="s", user="u", schema=_Shape, temperature=0.3)
    accepted = set(inspect.signature(Messages.create).parameters)
    assert set(fake.calls[0]) <= accepted, set(fake.calls[0]) - accepted


class _RejectingClient:
    def __init__(self, status_code):
        self.status_code = status_code
        self.calls = 0

    @property
    def messages(self):
        outer = self

        class _Rejected(Exception):
            status_code = outer.status_code

        class _M:
            def create(self, **kwargs):
                outer.calls += 1
                raise _Rejected("rejected")
        return _M()


def test_a_rejected_request_is_not_retried():
    fake = _RejectingClient(400)
    with pytest.raises(Exception):
        LLMClient(client=fake).structured(agent="test", model="m", system="s", user="u", schema=_Shape)
    assert fake.calls == 1


def test_throttling_is_still_retried():
    fake = _RejectingClient(429)
    with pytest.raises(Exception):
        LLMClient(client=fake).structured(agent="test", model="m", system="s", user="u", schema=_Shape)
    assert fake.calls == 3


def test_lambda_ships_the_sdk_version_the_tests_ran_on():
    # The Lambda once got anthropic 2.3 while everything was tested on 1.4, and Bedrock
    # rejected every call. Keep the deploy pin and the tested version identical.
    import re
    from importlib.metadata import version
    from pathlib import Path

    req = (Path(__file__).resolve().parents[2] / "deploy" / "requirements-lambda.txt").read_text()
    pin = re.search(r"^anthropic==(\S+)", req, re.M)
    assert pin, "pin anthropic to an exact version in deploy/requirements-lambda.txt"
    assert pin.group(1) == version("anthropic")


@pytest.mark.parametrize("bedrock, direct", [
    ("us.anthropic.claude-haiku-4-5-20251001-v1:0", "claude-haiku-4-5"),
    ("us.anthropic.claude-sonnet-4-6", "claude-sonnet-4-6"),
    ("anthropic.claude-sonnet-4-6-v1:0", "claude-sonnet-4-6"),
    ("claude-sonnet-4-6", "claude-sonnet-4-6"),
])
def test_direct_model_id(bedrock, direct):
    from llm.client import direct_model_id
    assert direct_model_id(bedrock) == direct


def test_direct_provider_sends_claude_api_model_ids():
    fake = _FakeClient('{"name": "a", "count": 1}')
    LLMClient(client=fake, provider="anthropic").structured(
        agent="t", model="us.anthropic.claude-sonnet-4-6", system="s", user="u", schema=_Shape)
    assert fake.calls[0]["model"] == "claude-sonnet-4-6"


def test_bedrock_is_the_default_provider(monkeypatch):
    monkeypatch.delenv("INTERVIEWAI_LLM_PROVIDER", raising=False)
    fake = _FakeClient('{"name": "a", "count": 1}')
    LLMClient(client=fake).structured(
        agent="t", model="us.anthropic.claude-sonnet-4-6", system="s", user="u", schema=_Shape)
    assert fake.calls[0]["model"] == "us.anthropic.claude-sonnet-4-6"


def test_retry_tokens_add_up():
    """Every try is billed, so a retried call must report all of them."""
    client = _SequenceClient(["not json", '{"name": "a", "count": 1}'])
    usage = type("U", (), {"input_tokens": 100, "output_tokens": 10})()
    original = _FakeMessage.__init__
    try:
        _FakeMessage.__init__ = lambda self, text: (original(self, text), setattr(self, "usage", usage))[0]
        sink = []
        LLMClient(client=client).structured(agent="a", model="m", system="s", user="u", schema=_Shape, sink=sink)
    finally:
        _FakeMessage.__init__ = original
    assert (sink[0].input_tokens, sink[0].output_tokens, sink[0].attempts) == (200, 20, 2)
