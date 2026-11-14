"""Abstraction fournisseur de LLM.

Le reste du code ne parle qu'à `LLMProvider`. Passer d'Ollama (local) à Claude ou
une autre API = écrire une nouvelle implémentation, sans toucher aux fonctionnalités.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterator, Protocol


@dataclass
class ToolCall:
    name: str
    arguments: dict[str, Any]


@dataclass
class ChatResult:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0
    prompt_seconds: float = 0.0  # temps de lecture du prompt (souvent le goulot sur CPU)

    @property
    def tokens_per_second(self) -> float:
        return self.output_tokens / self.seconds if self.seconds else 0.0


class LLMProvider(Protocol):
    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        system: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 2048,
    ) -> ChatResult: ...

    def stream(
        self, messages: list[dict[str, Any]], *, system: str | None = None, max_tokens: int = 2048
    ) -> Iterator[str]: ...


class EmbeddingProvider(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...
