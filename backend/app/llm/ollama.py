"""Implémentation Ollama (local) de LLMProvider et EmbeddingProvider."""
from __future__ import annotations

import json
import time
from typing import Any, Iterator

import httpx

from app import config
from app.llm.provider import ChatResult, ToolCall


class OllamaLLM:
    def __init__(
        self, model: str = config.LLM_MODEL, base_url: str = config.OLLAMA_URL, think: bool = False
    ):
        self.model = model
        # Les modèles « à raisonnement » consomment sinon tout num_predict en réflexion
        # interne et renvoient une réponse vide. Désactivé par défaut (lent sur CPU).
        self.think = think
        self.client = httpx.Client(base_url=base_url, timeout=httpx.Timeout(600.0))

    def _payload(self, messages, system, max_tokens, **extra) -> dict[str, Any]:
        msgs = ([{"role": "system", "content": system}] if system else []) + list(messages)
        return {
            "model": self.model,
            "messages": msgs,
            "think": self.think,
            "options": {"num_predict": max_tokens},
            **extra,
        }

    def chat(self, messages, *, system=None, tools=None, max_tokens=2048) -> ChatResult:
        payload = self._payload(messages, system, max_tokens, stream=False)
        if tools:
            payload["tools"] = tools
        t0 = time.perf_counter()
        r = self.client.post("/api/chat", json=payload)
        r.raise_for_status()
        data = r.json()
        msg = data.get("message", {})
        calls = [
            ToolCall(
                name=c["function"]["name"],
                arguments=c["function"]["arguments"]
                if isinstance(c["function"]["arguments"], dict)
                else json.loads(c["function"]["arguments"]),
            )
            for c in msg.get("tool_calls") or []
        ]
        # eval_duration (ns) = temps de génération pur, sans le chargement du modèle
        gen_s = data.get("eval_duration", 0) / 1e9 or (time.perf_counter() - t0)
        return ChatResult(
            text=msg.get("content", ""),
            tool_calls=calls,
            input_tokens=data.get("prompt_eval_count", 0),
            output_tokens=data.get("eval_count", 0),
            seconds=gen_s,
            prompt_seconds=data.get("prompt_eval_duration", 0) / 1e9,
        )

    def stream(self, messages, *, system=None, max_tokens=2048) -> Iterator[str]:
        payload = self._payload(messages, system, max_tokens, stream=True)
        with self.client.stream("POST", "/api/chat", json=payload) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if line:
                    chunk = json.loads(line)
                    piece = chunk.get("message", {}).get("content", "")
                    if piece:
                        yield piece


class OllamaEmbedder:
    def __init__(self, model: str = config.EMBED_MODEL, base_url: str = config.OLLAMA_URL):
        self.model = model
        self.client = httpx.Client(base_url=base_url, timeout=httpx.Timeout(600.0))

    def embed(self, texts: list[str]) -> list[list[float]]:
        r = self.client.post("/api/embed", json={"model": self.model, "input": texts})
        r.raise_for_status()
        return r.json()["embeddings"]
