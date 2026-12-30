import os
import re
import time
from typing import TYPE_CHECKING, Any, TypeVar
from pydantic import BaseModel
from llm.json_utils import extract_json
from llm.usage import CallUsage, log_call_usage

if TYPE_CHECKING:
    from anthropic import AnthropicBedrock

T = TypeVar("T", bound=BaseModel)


_BEDROCK_ID = re.compile(r"^(?:[a-z]{2}\.)?anthropic\.|(?:-\d{8})?-v\d+:\d+$")


def direct_model_id(model: str) -> str:
    """"us.anthropic.claude-haiku-4-5-20251001-v1:0" -> "claude-haiku-4-5": the same model on the Claude API."""
    return _BEDROCK_ID.sub("", model)


class LLMClient:
    """Thin, mockable wrapper over Claude on Bedrock.

    Pass a custom `client` in tests; in production it lazily builds an
    AnthropicBedrock client so importing this module never needs AWS creds.
    INTERVIEWAI_LLM_PROVIDER=anthropic (local evals only) uses the Claude API instead,
    signed in with `ant auth login` or ANTHROPIC_API_KEY, with the same models.
    """

    def __init__(self, client: "AnthropicBedrock | Any | None" = None, region: str = "us-east-1",
                 provider: str | None = None, sdk_options: dict[str, Any] | None = None):
        self._client = client
        self._sdk_options = sdk_options or {}  # e.g. timeout, or max_retries for the SDK's own hidden retries
        self._region = region
        self._direct = (provider or os.getenv("INTERVIEWAI_LLM_PROVIDER", "bedrock")) == "anthropic"

    def _ensure_client(self):
        if self._client is None:
            if self._direct:
                from anthropic import Anthropic
                self._client = Anthropic(**self._sdk_options)
            else:
                from anthropic import AnthropicBedrock
                self._client = AnthropicBedrock(aws_region=self._region, **self._sdk_options)
        return self._client

    def structured(self, *, agent: str, model: str, system: str, user: str,
                   schema: type[T], max_tokens: int = 2000,
                   max_retries: int = 2,
                   sink: list[CallUsage] | None = None,
                   temperature: float = 0.0) -> T:
        """Call the model and validate its output into `schema`.

        A single malformed response (unparseable JSON or wrong shape) must not
        kill a live interview turn. On a parse/validation failure we retry up to
        `max_retries` times, appending an explicit correction instruction so the
        model returns strict JSON. Only the final failure propagates.

        `agent` is a caller-supplied label (e.g. "interviewer") used only for
        cost/latency logging — passed explicitly rather than inferred from the
        call stack, since stack inference would silently mis-attribute cost the
        moment a caller wraps this in a helper.

        `temperature` defaults to 0.0: the same input should give the same verdict
        (the interviewer opts into a little variety for natural phrasing).

        `sink`, if given, additionally collects this call's CallUsage so a
        caller spanning several agent calls (a request handler, a graph run)
        can sum a total — every call is always logged to CloudWatch regardless.
        """
        client = self._ensure_client()
        if self._direct:
            model = direct_model_id(model)
        base_user = user
        last_error: Exception | None = None
        input_tokens = 0
        output_tokens = 0
        t0 = time.monotonic()

        for attempt in range(max_retries + 1):
            prompt = base_user
            if attempt > 0:
                prompt = (
                    f"{base_user}\n\n"
                    "IMPORTANT: Your previous response could not be parsed. "
                    "Respond with ONLY a single valid JSON object matching the "
                    "required schema. No prose, no markdown fences, no trailing text."
                )
            try:
                message = client.messages.create(
                    model=model,
                    max_tokens=max_tokens,
                    # The installed SDK's create() has no `temperature` parameter;
                    # Bedrock still honours it in the request body.
                    extra_body={"temperature": temperature},
                    system=system,
                    messages=[{"role": "user", "content": prompt}],
                )
                if getattr(message, "usage", None) is not None:
                    input_tokens += message.usage.input_tokens
                    output_tokens += message.usage.output_tokens
                text = message.content[0].text
                result = schema.model_validate(extract_json(text))
                usage = CallUsage(
                    agent=agent, model=model, latency_s=time.monotonic() - t0,
                    attempts=attempt + 1, success=True,
                    input_tokens=input_tokens, output_tokens=output_tokens,
                )
                log_call_usage(usage)
                if sink is not None:
                    sink.append(usage)
                return result
            except Exception as e:  # noqa: BLE001 — network/parse/validation, retry
                last_error = e
                # A rejected request (bad parameter, no model access) fails the same way
                # every time; retrying only pushes the caller past API Gateway's 30 s limit.
                status = getattr(e, "status_code", None)
                if isinstance(status, int) and 400 <= status < 500 and status not in (408, 409, 429):
                    break

        usage = CallUsage(
            agent=agent, model=model, latency_s=time.monotonic() - t0,
            attempts=max_retries + 1, success=False,
            input_tokens=input_tokens, output_tokens=output_tokens,
        )
        log_call_usage(usage)
        if sink is not None:
            sink.append(usage)
        assert last_error is not None
        raise last_error
