"""Implémentation Ollama (local) de LLMProvider et EmbeddingProvider."""
from __future__ import annotations

import json
import time
from typing import Any, Iterator

import httpx

from app import config
from app.llm.provider import ChatResult, ToolCall

# gemma4 laisse parfois fuiter son canal de réflexion dans `content` alors que think=False :
# « <|channel>thought\n…<channel|>réponse », souvent sans le jeton ouvrant (déjà consommé par
# Ollama), donc « thought\n<channel|>réponse ». On ne garde que ce qui suit la balise fermante.
_CHANNEL_OPEN, _CHANNEL_CLOSE = "<|channel>", "<channel|>"


def strip_reasoning(text: str) -> str:
    if not text:
        return text
    if _CHANNEL_CLOSE in text:
        text = text.rsplit(_CHANNEL_CLOSE, 1)[1]
    return text.replace(_CHANNEL_OPEN, "").lstrip()


def _strip_reasoning_stream(pieces: Iterator[str]) -> Iterator[str]:
    """Version flux : retient le début de la réponse tant qu'il peut s'agir du canal de réflexion."""
    buf, passthrough = "", False
    for piece in pieces:
        if passthrough:
            yield piece
            continue
        buf += piece
        if _CHANNEL_CLOSE in buf:
            passthrough = True
            rest = strip_reasoning(buf)
            if rest:
                yield rest
            continue
        head = buf.lstrip()
        if not (head.startswith(_CHANNEL_OPEN) or head.startswith("thought")
                or _CHANNEL_OPEN.startswith(head) or "thought".startswith(head)):
            passthrough = True
            yield buf
    if not passthrough and buf:
        yield strip_reasoning(buf)


class OllamaLLM:
    def __init__(
        self, model: str = config.LLM_MODEL, base_url: str = config.OLLAMA_URL, think: bool = False,
        seed: int | None = None, temperature: float | None = None,
    ):
        self.model = model
        self.seed = seed
        self.temperature = config.TEMPERATURE if temperature is None else temperature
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
            # use_mmap=False : sur Windows ARM, llama.cpp « repacke » les poids pour le CPU ARM
            # EN PLUS de la copie mmappée du fichier -> modèle compté deux fois en RAM
            # (mesuré : 15,3 Go -> 7,8 Go pour gemma4:12b).
            "options": {
                "num_predict": max_tokens, "use_mmap": False,
                "num_ctx": config.NUM_CTX,              # l'agent accumule les résultats d'outils
                "num_thread": config.NUM_THREAD,
                "temperature": self.temperature,
                **({"seed": self.seed} if self.seed is not None else {}),
            },
            "keep_alive": config.KEEP_ALIVE,  # court : sur 32 Go partagés, un 2e modèle chargé fait saturer la RAM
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
            text=strip_reasoning(msg.get("content", "")),
            tool_calls=calls,
            input_tokens=data.get("prompt_eval_count", 0),
            output_tokens=data.get("eval_count", 0),
            seconds=gen_s,
            prompt_seconds=data.get("prompt_eval_duration", 0) / 1e9,
        )

    def stream(self, messages, *, system=None, max_tokens=2048) -> Iterator[str]:
        return _strip_reasoning_stream(self._raw_stream(messages, system, max_tokens))

    def _raw_stream(self, messages, system, max_tokens) -> Iterator[str]:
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
        r = self.client.post("/api/embed", json={"model": self.model, "input": texts, "options": {"num_thread": config.NUM_THREAD}})
        r.raise_for_status()
        return r.json()["embeddings"]
