"""Versioned prompts and validated NVIDIA NIM responses."""

import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

from openai import APIError, BadRequestError, OpenAI
from pydantic import BaseModel, ValidationError

from backend.app.ta_data import settings

from .schemas import JobProfile, Profile

MODEL = "nvidia/nemotron-3.5-lightning-30b-a3b"
PROMPTS = Path(__file__).with_name("prompts")
T = TypeVar("T", bound=BaseModel)
logger = logging.getLogger(__name__)


class ProviderUnavailable(RuntimeError):
    pass


def completion(prompt: str, payload: dict, schema: dict) -> str:
    key = settings.nvidia_api_key.get_secret_value()
    if not key:
        raise ProviderUnavailable("NVIDIA matching is not configured.")
    messages = [{"role": "system", "content": prompt}, {"role": "user", "content": json.dumps(payload)}]
    with OpenAI(base_url="https://integrate.api.nvidia.com/v1", api_key=key,
                timeout=25, max_retries=0) as client:
        params = {"model": MODEL, "messages": messages, "temperature": 0.15, "max_tokens": 2100,
                  "extra_body": {"chat_template_kwargs": {"enable_thinking": False}}}
        try:
            result = client.chat.completions.create(**params, response_format={
                "type": "json_schema", "json_schema": {"name": "matching_response", "schema": schema},
            })
        except BadRequestError:
            logger.info('{"event":"matching.schema_transport_fallback"}')
            result = client.chat.completions.create(**params)
    return (result.choices[0].message.content or "") if result.choices else ""


def request_json(prompt_name: str, payload: dict, schema: type[T],
                 transport: Callable[[str, dict, dict], str] = completion) -> T:
    prompt = (PROMPTS / f"{prompt_name}.txt").read_text(encoding="utf-8").strip()
    structure = schema.model_json_schema()
    prompt += "\nReturn a JSON object conforming to this schema:\n" + json.dumps(structure)
    request = dict(payload)
    for attempt in range(1, 4):
        try:
            content = transport(prompt, request, structure).strip()
            if content.startswith(chr(96) * 3):
                content = content.split("\n", 1)[-1].removesuffix(chr(96) * 3).strip()
            return schema.model_validate_json(content)
        except ValidationError as error:
            issues = [{"path": ".".join(map(str, entry["loc"])), "rule": entry["type"]}
                      for entry in error.errors(include_input=False, include_context=False)]
            logger.warning(json.dumps({"event": "matching.validation_failed", "prompt": prompt_name,
                                       "attempt": attempt, "issues": issues}))
            request["validation_feedback"] = issues
        except APIError as error:
            logger.warning(json.dumps({"event": "matching.provider_error", "prompt": prompt_name,
                                       "error": type(error).__name__}))
            raise ProviderUnavailable("NVIDIA could not complete the request.") from error
    raise ProviderUnavailable("NVIDIA returned an invalid structured response after three attempts.")


def parse(kind: str, text: str,
          transport: Callable[[str, dict, dict], str] = completion) -> Profile | JobProfile:
    schema = Profile if kind == "resume" else JobProfile
    return request_json("parse-v1", {"document_type": kind, "document": text}, schema, transport)

