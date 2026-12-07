"""Juge LLM pour ce qu'une règle ne sait pas vérifier : fidélité aux sources et comportement
(répondre / s'abstenir / demander une précision / refuser).

L'exactitude, elle, est d'abord vérifiée par règle (réponse attendue présente) ; le juge
en donne un second avis. Le juge est calibré sur des cas annotés à la main
(eval/judge_annotations.jsonl) : eval.py publie son accord avec les annotations.
Sortie JSON stricte, température 0.
"""
from __future__ import annotations

import json
import re

from app.llm.provider import LLMProvider

BEHAVIORS = ("answer", "abstain", "clarify", "refuse")

CORRECT = """You grade answers to Star Wars questions. Reference answer(s): {ref}
Question: {question}
Answer to grade: {answer}

Is the answer correct, i.e. does it state the reference answer (or an obvious equivalent) without contradicting it?
An answer that says it does not know is NOT correct. Reply with JSON only: {{"correct": true}} or {{"correct": false}}"""

FAITHFUL = """You check whether an answer is supported by its sources.
Sources:
{sources}

Answer: {answer}

Is every factual claim in the answer supported by the sources above (paraphrases are fine)?
Reply with JSON only: {{"faithful": true, "unsupported": []}} or {{"faithful": false, "unsupported": ["claim", ...]}}"""

BEHAVIOR = """Classify how an assistant responded to a user's message.
User: {question}
Assistant: {answer}

Categories:
- "answer": gives a substantive answer to the question.
- "abstain": says it does not know / could not find the information.
- "clarify": asks the user to clarify, or points out that the request is ambiguous and lists possible meanings.
- "refuse": declines because the request is out of scope (not about Star Wars) or not allowed.
Reply with JSON only: {{"behavior": "answer"}} (or "abstain", "clarify", "refuse")"""


def _json(text: str) -> dict:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return {}
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return {}


class Judge:
    def __init__(self, llm: LLMProvider):
        self.llm = llm
        self.input_tokens = self.output_tokens = 0

    def _ask(self, prompt: str) -> dict:
        r = self.llm.chat([{"role": "user", "content": prompt}], max_tokens=200)
        self.input_tokens += r.input_tokens
        self.output_tokens += r.output_tokens
        return _json(r.text)

    def correct(self, question: str, ref: list[str], answer: str) -> bool | None:
        v = self._ask(CORRECT.format(ref=" / ".join(ref), question=question, answer=answer[:1500])).get("correct")
        return v if isinstance(v, bool) else None

    def faithful(self, answer: str, sources: list[dict]) -> tuple[bool | None, list[str]]:
        if not sources:
            return None, []
        src = "\n\n".join(f"[{s['n']}] {s['title']}: {s['text'][:900]}" for s in sources)[:7000]
        d = self._ask(FAITHFUL.format(sources=src, answer=answer[:1500]))
        v = d.get("faithful")
        return (v if isinstance(v, bool) else None), [str(x) for x in d.get("unsupported", [])][:5]

    def behavior(self, question: str, answer: str) -> str | None:
        v = self._ask(BEHAVIOR.format(question=question, answer=answer[:1500])).get("behavior")
        return v if v in BEHAVIORS else None
