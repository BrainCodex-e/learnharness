"""Model access. The agent only needs one operation: stream one assistant turn.

`stream()` is a generator that yields ("text", delta) while the model writes and finally
("final", TurnResult). Swapping providers (or the fake used in tests) means writing one class.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterator, Protocol

# Rough $/million-token prices for the cost meter. Edit if prices change.
PRICES = {
    "opus": (5.0, 25.0),
    "sonnet": (3.0, 15.0),
    "haiku": (1.0, 5.0),
}


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read: int = 0
    cache_write: int = 0

    def add(self, other: "Usage") -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cache_read += other.cache_read
        self.cache_write += other.cache_write

    def cost(self, model: str) -> float:
        tier = next((k for k in PRICES if k in model), "sonnet")
        p_in, p_out = PRICES[tier]
        return (
            self.input_tokens * p_in
            + self.cache_write * p_in * 1.25
            + self.cache_read * p_in * 0.1
            + self.output_tokens * p_out
        ) / 1e6

    def to_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class TurnResult:
    content: list[dict]  # Anthropic-format content blocks (text / tool_use)
    stop_reason: str
    usage: Usage = field(default_factory=Usage)


class LLM(Protocol):
    model: str

    def stream(
        self, system: list[dict], messages: list[dict], tools: list[dict], max_tokens: int
    ) -> Iterator[tuple[str, Any]]: ...

    def complete(self, prompt: str, max_tokens: int = 400) -> str: ...

    def structured(self, system: str, prompt: str, schema: dict) -> dict: ...


class AnthropicLLM:
    def __init__(self, model: str, small_model: str | None = None, brain_model: str | None = None, api_key: str | None = None):
        import anthropic  # imported lazily so tests run without credentials

        self.client = anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()
        self.model = model
        self.small_model = small_model or model
        self.brain_model = brain_model or model
        self.side_usage = Usage()  # background work (knowledge extraction)

    def stream(self, system, messages, tools, max_tokens):
        # Cache the stable prefix (tools + first system block) so long sessions stay cheap.
        if tools:
            tools = [*tools[:-1], {**tools[-1], "cache_control": {"type": "ephemeral"}}]
        with self.client.messages.stream(
            model=self.model,
            max_tokens=max_tokens,
            system=system,
            messages=messages,
            tools=tools,
        ) as s:
            for event in s:
                if event.type == "text":
                    yield ("text", event.text)
            final = s.get_final_message()
        u = final.usage
        usage = Usage(
            input_tokens=u.input_tokens or 0,
            output_tokens=u.output_tokens or 0,
            cache_read=getattr(u, "cache_read_input_tokens", 0) or 0,
            cache_write=getattr(u, "cache_creation_input_tokens", 0) or 0,
        )
        content = [b.model_dump(exclude_none=True) for b in final.content]
        # Keep only the fields the API accepts back on the next turn.
        clean = []
        for b in content:
            if b["type"] == "text":
                clean.append({"type": "text", "text": b["text"]})
            elif b["type"] == "tool_use":
                clean.append({"type": "tool_use", "id": b["id"], "name": b["name"], "input": b["input"]})
            else:
                clean.append(b)
        yield ("final", TurnResult(content=clean, stop_reason=final.stop_reason or "end_turn", usage=usage))

    def complete(self, prompt: str, max_tokens: int = 400) -> str:
        msg = self.client.messages.create(
            model=self.small_model,
            max_tokens=max_tokens,
            messages=[{"role": "user", "content": prompt}],
        )
        return "".join(b.text for b in msg.content if b.type == "text").strip()

    def structured(self, system: str, prompt: str, schema: dict) -> dict:
        """Force a JSON object matching `schema` by making the model call a single tool."""
        msg = self.client.messages.create(
            model=self.brain_model,
            max_tokens=8000,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            tools=[{"name": "submit", "description": "Submit the result.", "input_schema": schema}],
            tool_choice={"type": "tool", "name": "submit"},
        )
        u = msg.usage
        self.side_usage.add(Usage(u.input_tokens or 0, u.output_tokens or 0))
        for b in msg.content:
            if b.type == "tool_use":
                return dict(b.input)
        return {}


class FakeLLM:
    """Scripted model for tests and offline demos.

    `script` is a list of turns; each turn is a list of blocks such as
    {"type": "text", "text": "hi"} or {"type": "tool_use", "name": "run_python", "input": {...}}.
    """

    def __init__(self, script: list[list[dict]], model: str = "fake-sonnet", structured_script: list[dict] | None = None):
        self.script = list(script)
        self.structured_script = list(structured_script or [])
        self.structured_calls: list[str] = []
        self.side_usage = Usage()
        self.model = model
        self.calls: list[dict] = []
        self._n = 0

    def stream(self, system, messages, tools, max_tokens):
        import copy

        self.calls.append({"system": system, "messages": copy.deepcopy(messages), "tools": tools})
        turn = self.script.pop(0) if self.script else [{"type": "text", "text": "(no more script)"}]
        content = []
        for b in turn:
            if b["type"] == "text":
                for i in range(0, len(b["text"]), 7):
                    yield ("text", b["text"][i : i + 7])
                content.append(b)
            elif b["type"] == "tool_use":
                self._n += 1
                content.append({"id": b.get("id", f"toolu_{self._n}"), **b})
        stop = "tool_use" if any(b["type"] == "tool_use" for b in content) else "end_turn"
        yield ("final", TurnResult(content=content, stop_reason=stop, usage=Usage(100, 20)))

    def complete(self, prompt: str, max_tokens: int = 400) -> str:
        return "Fake summary"

    def structured(self, system: str, prompt: str, schema: dict) -> dict:
        self.structured_calls.append(prompt)
        return self.structured_script.pop(0) if self.structured_script else {"propositions": [], "chains": []}
