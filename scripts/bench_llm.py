"""Banc d'essai du modèle local : vitesse, culture Star Wars, appel d'outils, embeddings.

Usage : python scripts/bench_llm.py [modele]
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.llm.ollama import OllamaEmbedder, OllamaLLM  # noqa: E402

QUESTIONS = [
    ("Who was Anakin Skywalker's Jedi Master?", "obi-wan"),
    ("On which planet was Luke Skywalker raised?", "tatooine|tatoine"),
    ("In which year (BBY/ABY) did the Battle of Yavin take place?", "0"),
    ("Who created the clone army for the Republic? Name the species/planet.", "kamino"),
    ("What is the name of Grand Admiral Thrawn's species?", "chiss"),
    ("Who killed Mace Windu? Answer briefly.", "palpatine|sidious"),
    ("In Star Wars Legends, who did Luke Skywalker marry?", "mara jade"),
    ("What is the name of the Mandalorian's foundling in The Mandalorian?", "grogu"),
    ("In which galactic region is Coruscant?", "core"),
    ("Who is the leader of the First Order before Kylo Ren?", "snoke"),
]

TOOL = {
    "type": "function",
    "function": {
        "name": "get_events",
        "description": "Get Star Wars events between two dates. Dates are numbers: negative = BBY, positive = ABY.",
        "parameters": {
            "type": "object",
            "properties": {
                "date_from": {"type": "number"},
                "date_to": {"type": "number"},
                "continuity": {"type": "string", "enum": ["canon", "legends", "both"]},
            },
            "required": ["date_from", "date_to"],
        },
    },
}


def main(model: str) -> None:
    llm = OllamaLLM(model=model)
    print(f"== Modèle : {model}")

    t0 = time.perf_counter()
    llm.chat([{"role": "user", "content": "Say OK."}], max_tokens=5)
    print(f"Chargement + 1er appel : {time.perf_counter() - t0:.1f}s")

    ok, speeds = 0, []
    for q, expected in QUESTIONS:
        r = llm.chat([{"role": "user", "content": q + " Answer in one short sentence."}], max_tokens=200)
        good = any(e in r.text.lower() for e in expected.split("|"))
        ok += good
        speeds.append(r.tokens_per_second)
        print(f"  [{'OK' if good else '??'}] {q}\n       -> {r.text.strip()[:160]}")
    print(f"Culture : {ok}/{len(QUESTIONS)}  |  vitesse moyenne : {sum(speeds) / len(speeds):.1f} tokens/s")

    r = llm.chat(
        [{"role": "user", "content": "What happened in the Canon timeline between 22 BBY and 19 BBY? Use the tool."}],
        tools=[TOOL],
        max_tokens=300,
    )
    print(f"Appel d'outil : {[(c.name, c.arguments) for c in r.tool_calls] or 'AUCUN — texte : ' + r.text[:200]}")

    emb = OllamaEmbedder()
    emb.embed(["warmup"])  # chargement du modèle hors mesure
    # ~350 tokens par texte, proche de la taille réelle d'un chunk
    batch = [f"Passage {i}. " + "Luke Skywalker was a Jedi Master from Tatooine. " * 35 for i in range(32)]
    t0 = time.perf_counter()
    vecs = emb.embed(batch)
    dt = time.perf_counter() - t0
    print(f"Embeddings ({emb.model}) : dim={len(vecs[0])}, {len(batch) / dt:.1f} textes/s")


def bench_prompt(model: str) -> None:
    """Vitesse de LECTURE d'un long contexte (ce qui domine le temps de réponse en Q&A)."""
    llm = OllamaLLM(model=model)
    ctx = "\n".join(f"[{i}] The planet number {i} has a desert climate and two moons, ruled by clan {i * 7}." for i in range(120))
    r = llm.chat([{"role": "user", "content": ctx + "\n\nWhich clan rules planet 42? Answer with the number only."}], max_tokens=10)
    print(f"Lecture : {r.input_tokens} tokens en {r.prompt_seconds:.1f}s = {r.input_tokens / max(r.prompt_seconds, 1e-6):.0f} tokens/s"
          f" | génération {r.tokens_per_second:.1f} tokens/s | réponse: {r.text.strip()!r}")


if __name__ == "__main__":
    m = sys.argv[1] if len(sys.argv) > 1 else "gemma4:12b"
    if "--prompt-only" in sys.argv:
        bench_prompt(m)
    else:
        main(m)
        bench_prompt(m)
