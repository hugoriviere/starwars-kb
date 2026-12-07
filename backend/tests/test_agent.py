"""Tests de la boucle d'agent et des règles métier, avec un faux LLM scripté (sans Ollama).
Nécessitent la base data/processed/kb.sqlite."""
import pytest

from app import config
from app.agent import entities, notebook, rules
from app.agent.loop import Agent
from app.agent.tools import ToolContext
from app.kb.queries import db
from app.llm.provider import ChatResult, ToolCall

pytestmark = pytest.mark.skipif(not config.DB_PATH.exists(), reason="knowledge base not built")
KANAN_EZRA_PASSAGE = 197636  # passage de l'article Kanan Jarrus qui nomme Ezra


class ScriptedLLM:
    """Renvoie une suite de réponses préparées ; enregistre les messages reçus."""

    def __init__(self, script):
        self.script, self.seen = list(script), []

    def chat(self, messages, *, system=None, tools=None, max_tokens=2048):
        self.seen.append((list(messages), tools))
        step = self.script.pop(0) if self.script else ("final", "done")
        if step[0] == "final":
            return ChatResult(text=step[1], input_tokens=100, output_tokens=10)
        return ChatResult(text="", tool_calls=[ToolCall(n, a) for n, a in step[1]], input_tokens=100, output_tokens=10)


@pytest.fixture
def env(tmp_path):
    nb = notebook.connect(tmp_path / "nb.sqlite")
    with db() as con:
        ids = {n: entities.find(con, n)[0]["entity_id"] for n in ("Kanan Jarrus", "Ezra Bridger", "Luke Skywalker", "Anakin Skywalker")}
        yield con, nb, ids


def add_call(ids, rel="master_of", src="Kanan Jarrus", dst="Ezra Bridger"):
    return ("tools", [("add_relation", {"relation": rel, "src_id": ids[src], "dst_id": ids[dst], "source_passage_id": KANAN_EZRA_PASSAGE})])


def test_write_waits_for_confirmation_then_executes(env):
    con, nb, ids = env
    llm = ScriptedLLM([add_call(ids), ("final", "Recorded [1].")])
    agent = Agent(llm, ToolContext(con, nb, "t"))
    st = agent.start("record it")
    assert st.status == "awaiting_confirmation"
    assert notebook.list_entries(nb, "t") == []          # rien d'écrit avant la confirmation
    st = agent.resume(st, confirmed=True)
    assert st.status == "done"
    assert len(notebook.list_entries(nb, "t")) == 1


def test_declined_action_writes_nothing(env):
    con, nb, ids = env
    agent = Agent(ScriptedLLM([add_call(ids), ("final", "OK, not recorded.")]), ToolContext(con, nb, "t"))
    st = agent.resume(agent.start("record it"), confirmed=False)
    assert st.status == "done" and notebook.list_entries(nb, "t") == []
    assert any(s["type"] == "confirmation" and not s["confirmed"] for s in st.steps)


def test_rule_violation_is_returned_to_model(env):
    con, nb, ids = env
    llm = ScriptedLLM([add_call(ids, "parent_of", "Luke Skywalker", "Anakin Skywalker"), ("final", "Impossible.")])
    st = Agent(llm, ToolContext(con, nb, "t")).start("record it")
    assert st.status == "done"                           # pas de confirmation demandée
    tool_msg = [m for m in llm.seen[1][0] if m["role"] == "tool"][-1]
    assert "rule violated" in tool_msg["content"] and "cannot be a parent" in tool_msg["content"]


def test_tool_error_returned_not_raised(env):
    con, nb, ids = env
    llm = ScriptedLLM([("tools", [("get_entity", {"entity_id": "abc"}), ("nope", {})]), ("final", "sorry")])
    st = Agent(llm, ToolContext(con, nb, "t")).start("q")
    errors = [s for s in st.steps if s["type"] == "tool" and s["error"]]
    assert len(errors) == 2 and st.status == "done"


def test_loop_is_bounded(env):
    con, nb, ids = env
    llm = ScriptedLLM([("tools", [("list_notebook", {})])] * 50)
    st = Agent(llm, ToolContext(con, nb, "t"), max_steps=4).start("loop forever")
    assert st.llm_calls == 4 and st.status == "stopped"
    assert llm.seen[-1][1] is None                       # dernier appel forcé sans outils


def test_entity_facts_are_citable(env):
    """Ce que find_entity / get_entity montrent au modèle doit être une source citable complète."""
    from app.agent.tools import find_entity, get_entity
    con, nb, ids = env
    ctx = ToolContext(con, nb, "t")
    c = find_entity(ctx, {"name": "Kanan Jarrus"})["candidates"][0]
    assert c["source"] == 1 and ctx.sources[0]["text"]
    n_before = len(ctx.sources)
    assert get_entity(ctx, {"entity_id": c["entity_id"]})["source"] == 1   # même entité -> même source, enrichie
    assert len(ctx.sources) == n_before
    text = ctx.sources[0]["text"]
    assert "apprentices:" in text and "Ezra Bridger" in text and text.count(text.split("\n")[0]) == 1


def test_duplicate_and_dates(env):
    con, nb, ids = env
    args = {"relation": "master_of", "src_id": ids["Kanan Jarrus"], "dst_id": ids["Ezra Bridger"], "source_passage_id": KANAN_EZRA_PASSAGE}
    notebook.add(nb, "t", rules.check_add(con, nb, "t", args))
    with pytest.raises(rules.RuleError, match="duplicate"):
        rules.check_add(con, nb, "t", args)
    with pytest.raises(rules.RuleError, match="already dead"):
        rules.check_add(con, nb, "t2", {**args, "relation": "met", "at_date": "10 ABY"})
