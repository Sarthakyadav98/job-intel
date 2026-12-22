"""Who writes the draft.

- `AnthropicDrafter`: calls the Claude API (needs ANTHROPIC_API_KEY) and forces a
  structured answer through a tool, so the output is always subject + body + fact keys.
- No engine configured: `jobintel draft prompt <id>` prints the same prompt for Claude
  Code or a Claude chat, and `jobintel draft add <id>` stores the answer. Both paths go
  through the same guards.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Protocol

from jobintel.outreach.prompt import TOOL_SCHEMA


@dataclass(frozen=True)
class DraftOut:
    subject: str
    body: str
    fact_keys: list[str]


class DrafterError(Exception):
    pass


class Drafter(Protocol):
    name: str

    def write(self, system: str, user: str) -> DraftOut: ...


class AnthropicDrafter:
    name = "anthropic"

    def __init__(self, model: str, client=None, max_tokens: int = 1500) -> None:
        self.model = model
        self.max_tokens = max_tokens
        if client is None:
            if not os.environ.get("ANTHROPIC_API_KEY"):
                raise DrafterError("ANTHROPIC_API_KEY is not set; use `jobintel draft prompt` instead")
            import anthropic

            client = anthropic.Anthropic()
        self.client = client

    def write(self, system: str, user: str) -> DraftOut:
        response = self.client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=system,
            tools=[TOOL_SCHEMA],
            tool_choice={"type": "tool", "name": TOOL_SCHEMA["name"]},
            messages=[{"role": "user", "content": user}],
        )
        for block in response.content:
            if getattr(block, "type", None) == "tool_use":
                data = block.input
                return DraftOut(
                    subject=str(data.get("subject", "")).strip(),
                    body=str(data.get("body_markdown", "")).strip(),
                    fact_keys=[str(k) for k in data.get("fact_keys", [])],
                )
        raise DrafterError("the model did not return a draft")
