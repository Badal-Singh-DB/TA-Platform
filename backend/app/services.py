import json
from typing import Any

from openai import OpenAI

from .db import settings


def generate_draft(brief: str, channel: str) -> dict[str, str]:
    if not settings.nvidia_api_key:
        raise RuntimeError("NVIDIA_API_KEY is not configured. Add it to your .env file.")

    client = OpenAI(base_url=settings.nvidia_base_url, api_key=settings.nvidia_api_key)
    completion = client.chat.completions.create(
        model="nvidia/nemotron-3.5-super-vl-120b-a12b",
        messages=[
            {
                "role": "system",
                "content": (
                    "You are an experienced fashion and lifestyle editor. Return only valid JSON "
                    "with title, excerpt, and body keys. Keep the voice vivid, specific, and human."
                ),
            },
            {
                "role": "user",
                "content": f"Create {channel} content from this brief:\n{brief}",
            },
        ],
        temperature=0.8,
        top_p=0.95,
        max_tokens=1800,
        seed=42,
        extra_body={"chat_template_kwargs": {"enable_thinking": True}},
    )
    raw = completion.choices[0].message.content or ""
    try:
        parsed: Any = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("The content service returned an invalid draft. Please try again.") from exc
    if not all(isinstance(parsed.get(key), str) and parsed[key].strip() for key in ("title", "excerpt", "body")):
        raise RuntimeError("The content service returned an incomplete draft. Please try again.")
    return {key: parsed[key].strip() for key in ("title", "excerpt", "body")}
