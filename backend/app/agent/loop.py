"""Boucle de l'agent, écrite à la main (composant « sans framework » exigé par la consigne).

    LLM -> appels d'outils -> résultats -> LLM -> … -> réponse finale

Garde-fous :
  * boucle BORNÉE : au plus MAX_STEPS appels au LLM et un budget de tokens ; à la
    dernière étape le modèle est forcé de répondre sans outils ;
  * erreurs d'outils (mauvais argument, règle métier violée) RENVOYÉES au modèle comme
    résultat d'outil, pour qu'il se corrige au lieu de planter ;
  * actions d'écriture : validées par le code (rules.py) puis SUSPENDUES ; l'exécution
    reprend avec `resume(state, confirmed)` quand l'utilisateur a répondu.
L'état (`AgentState`) est sérialisable : l'interface peut attendre la confirmation
entre deux requêtes.
"""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass, field

from app.agent import rules, tools
from app.agent.tools import READ_TOOLS, ToolContext, ToolError
from app.llm.provider import LLMProvider

MAX_STEPS = 8
TOKEN_BUDGET = 40_000          # tokens (entrée + sortie) cumulés sur toute l'exécution
RESULT_CHARS = 3500            # un résultat d'outil trop long est tronqué avant d'être relu par le modèle
ANSWER_TOKENS = 700

SYSTEM = """You are a Star Wars lore investigator working on the {continuity} continuity. You answer questions and \
maintain the user's personal relation notebook, using ONLY your tools and their results.

How to work:
- Use tools to gather facts: find_entity to get entity ids, get_entity / get_relations for structured records, \
search_passages for text. Do not rely on your own memory.
- Every factual claim in your final answer cites its source number in brackets, e.g. [2] or [1][3].
- If the tools return nothing that answers the question, say exactly: "I could not find this in the knowledge base."
- If the request is ambiguous (e.g. find_entity returns several plausible people, or the user does not say which one), \
ask ONE short clarifying question instead of guessing.
- If the request is not about Star Wars, politely refuse in one sentence.
- To record a relation: get both entity ids, find a passage (search_passages) that names both entities and supports \
the relation, then call add_relation with its passage_id. To delete: list_notebook then remove_relation.
- Write actions are checked by rules and need the user's confirmation. If a tool returns an error, fix your call or \
explain the problem. Never claim an action was done unless its tool result says "ok": true.
- Final answers are concise (2 to 6 sentences)."""


@dataclass
class AgentState:
    run_id: str
    question: str
    messages: list[dict]
    steps: list[dict] = field(default_factory=list)       # trace : appels LLM, outils, confirmations
    status: str = "running"                               # running | awaiting_confirmation | done | stopped
    pending: dict | None = None                           # action d'écriture en attente de confirmation
    answer: str = ""
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0

    def to_json(self) -> dict:
        return asdict(self)


def _clip(obj) -> str:
    s = json.dumps(obj, ensure_ascii=False, default=str)
    return s if len(s) <= RESULT_CHARS else s[:RESULT_CHARS] + ' …"(truncated)"'


class Agent:
    def __init__(self, llm: LLMProvider, ctx: ToolContext, max_steps: int = MAX_STEPS, token_budget: int = TOKEN_BUDGET):
        self.llm, self.ctx = llm, ctx
        self.max_steps, self.token_budget = max_steps, token_budget

    # ---------------------------------------------------------------- API publique
    def start(self, question: str, history: list[dict] | None = None) -> AgentState:
        msgs = [{"role": "system", "content": SYSTEM.format(continuity=self.ctx.continuity)}]
        msgs += list(history or []) + [{"role": "user", "content": question}]
        st = AgentState(run_id=uuid.uuid4().hex[:12], question=question, messages=msgs)
        return self._run(st)

    def resume(self, st: AgentState, confirmed: bool) -> AgentState:
        """Reprend après la réponse de l'utilisateur à une demande de confirmation."""
        if st.status != "awaiting_confirmation" or not st.pending:
            raise ValueError("no action is waiting for confirmation")
        p, st.pending = st.pending, None
        t0 = time.perf_counter()
        if confirmed:
            try:
                result = tools.execute_write(self.ctx, p["tool"], p["args"], st.run_id)
            except rules.RuleError as e:  # l'état a changé depuis la proposition
                result = {"error": str(e)}
        else:
            result = {"error": "The user declined this action. Do not retry it; acknowledge and stop."}
        st.steps.append({"type": "confirmation", "tool": p["tool"], "description": p["description"],
                         "confirmed": confirmed, "result": result, "seconds": round(time.perf_counter() - t0, 3)})
        st.messages.append({"role": "tool", "tool_name": p["tool"], "content": _clip(result)})
        for name in p.get("skipped", []):
            st.messages.append({"role": "tool", "tool_name": name,
                                "content": _clip({"error": "not executed: only one write action at a time; call it again"})})
        st.status = "running"
        return self._run(st)

    # ---------------------------------------------------------------- boucle
    def _run(self, st: AgentState) -> AgentState:
        while st.status == "running":
            last = st.llm_calls >= self.max_steps - 1 or st.input_tokens + st.output_tokens >= self.token_budget
            if last:
                st.messages.append({"role": "user", "content": "Step or token budget reached: give your final answer "
                                    "now with the information you already have, citing sources."})
            t0 = time.perf_counter()
            try:
                r = self.llm.chat(st.messages, tools=None if last else tools.SCHEMAS, max_tokens=ANSWER_TOKENS)
            except Exception as e:  # noqa: BLE001 — LLM indisponible : on arrête proprement
                st.steps.append({"type": "llm", "error": f"{e.__class__.__name__}: {e}"})
                st.status, st.answer = "stopped", "The language model failed; please retry."
                break
            dt = time.perf_counter() - t0
            st.llm_calls += 1
            st.input_tokens += r.input_tokens
            st.output_tokens += r.output_tokens
            st.seconds += dt
            calls = [] if last else r.tool_calls
            st.steps.append({"type": "llm", "step": st.llm_calls, "input_tokens": r.input_tokens,
                             "output_tokens": r.output_tokens, "seconds": round(dt, 2), "text": r.text[:1500],
                             "tool_calls": [{"name": c.name, "arguments": c.arguments} for c in calls]})
            st.messages.append({"role": "assistant", "content": r.text,
                                **({"tool_calls": [{"function": {"name": c.name, "arguments": c.arguments}} for c in calls]}
                                   if calls else {})})
            if not calls:
                st.answer = r.text.strip()
                st.status = "stopped" if last else "done"  # stopped = réponse forcée par la borne
                break
            for i, c in enumerate(calls):
                if self._call(st, c.name, c.arguments if isinstance(c.arguments, dict) else {}):
                    st.pending["skipped"] = [x.name for x in calls[i + 1:]]
                    st.status = "awaiting_confirmation"
                    st.answer = f"Please confirm: {st.pending['description']}"
                    break
        return st

    def _call(self, st: AgentState, name: str, args: dict) -> bool:
        """Exécute un appel d'outil ; renvoie True si une action attend une confirmation."""
        t0 = time.perf_counter()
        effect = tools.EFFECT.get(name)
        step = {"type": "tool", "name": name, "arguments": args, "effect": effect}
        if effect is None:
            result = {"error": f"unknown tool {name!r}; available: {sorted(tools.EFFECT)}"}
        elif effect == tools.WRITE:
            try:
                entry = tools.validate_write(self.ctx, name, args)
            except rules.RuleError as e:
                result = {"error": f"rule violated: {e}"}
            else:
                st.pending = {"tool": name, "args": args, "entry": entry, "description": rules.describe(name, entry)}
                step.update(result="awaiting user confirmation", description=st.pending["description"],
                            seconds=round(time.perf_counter() - t0, 3))
                st.steps.append(step)
                return True
        else:
            try:
                result = READ_TOOLS[name](self.ctx, args)
            except ToolError as e:
                result = {"error": str(e)}
            except Exception as e:  # noqa: BLE001 — bug d'outil : renvoyé au modèle, tracé
                result = {"error": f"tool failure: {e.__class__.__name__}: {e}"}
        step.update(result=_clip(result)[:800], error="error" in result, seconds=round(time.perf_counter() - t0, 3))
        st.steps.append(step)
        st.messages.append({"role": "tool", "tool_name": name, "content": _clip(result)})
        return False
