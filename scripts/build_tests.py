"""Génère tests.jsonl (le protocole de test commun aux 4 niveaux).

Chaque fait des cas `in_docs` a été vérifié dans la base (voir scripts/check_tests.py) :
l'article de référence contient un passage qui correspond à `evidence`.
Un passage est jugé PERTINENT (Recall@5, MRR) s'il correspond à `evidence` ET qu'il vient
de l'article de référence ou nomme le sujet (`subject`).

Usage : python scripts/build_tests.py
"""
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# question, réponses acceptées (sous-chaînes, minuscules), article de référence, sujet, preuve, difficulté
QA = [
    ("What species is the bounty hunter Cad Bane?", ["duros"], "Cad Bane", r"Bane", r"\bDuros\b", "medium"),
    ("Who was Kanan Jarrus's Jedi Master before Order 66?", ["depa billaba", "billaba"], "Kanan Jarrus", r"Kanan|Caleb Dume", r"Billaba", "medium"),
    ("What species is Hera Syndulla?", ["twi'lek", "twilek"], "Hera Syndulla", r"Hera", r"Twi'lek", "easy"),
    ("What is the name of Hera Syndulla's father?", ["cham"], "Hera Syndulla", r"Hera", r"Cham Syndulla", "medium"),
    ("On which planet did Ezra Bridger grow up?", ["lothal"], "Ezra Bridger", r"Ezra", r"\bLothal\b", "easy"),
    ("Who killed Jango Fett during the Battle of Geonosis?", ["mace windu", "windu"], "Jango Fett", r"Jango", r"Windu", "easy"),
    ("Which Rebel intelligence officer reprogrammed the droid K-2SO and became his partner?", ["cassian"], "K-2SO", r"K-2SO|K-2", r"Cassian", "easy"),
    ("Which extremist rebel leader raised Jyn Erso after her mother died?", ["saw gerrera", "gerrera"], "Jyn Erso", r"Jyn", r"Gerrera", "medium"),
    ("What was the first name of Jyn Erso's mother?", ["lyra"], "Jyn Erso", r"Jyn|Erso", r"Lyra", "medium"),
    ("Who is the genetic template of the clone girl Omega?", ["jango fett", "jango"], "Omega", r"Omega", r"Jango Fett", "medium"),
    ("What species is Ahsoka Tano?", ["togruta"], "Ahsoka Tano", r"Ahsoka", r"Togruta", "easy"),
    ("Which IG-series droid was reprogrammed to protect Din Djarin and Grogu?", ["ig-11"], "IG-11", r"IG-11", r"Din Djarin|Grogu", "medium"),
    ("What is the name of Bo-Katan Kryze's sister, the Duchess of Mandalore?", ["satine"], "Bo-Katan Kryze", r"Bo-Katan|Kryze", r"Satine", "easy"),
    ("On which planet was the Imperial prison where Kino Loy was a floor manager?", ["narkina 5", "narkina"], "Kino Loy", r"Kino|Loy", r"Narkina", "obscure"),
    ("For whom does Kleya Marki work as an assistant in an antiques shop on Coruscant?", ["luthen"], "Kleya Marki", r"Kleya", r"Luthen", "obscure"),
    ("What is the name of Syril Karn's mother?", ["eedy"], "Syril Karn", r"Syril|Karn", r"Eedy", "obscure"),
    ("Who is Mon Mothma's husband?", ["perrin"], "Mon Mothma", r"Mothma", r"Perrin", "obscure"),
    ("What is the nickname of C1-10P, the astromech droid of the Ghost crew?", ["chopper"], "C1-10P", r"C1-10P|Chopper", r"Chopper", "easy"),
    ("What species is Garazeb Orrelios?", ["lasat"], "Garazeb Orrelios", r"Zeb|Orrelios", r"Lasat", "medium"),
    ("What species is the Grand Inquisitor?", ["pau'an", "pauan"], "Grand Inquisitor", r"Grand Inquisitor", r"Pau'an", "medium"),
    ("Which planet, seat of the New Republic Senate, was destroyed by Starkiller Base?", ["hosnian prime", "hosnian"], "Hosnian Prime", r"Hosnian|Starkiller", r"Hosnian", "medium"),
    ("What is the name of Poe Dameron's mother?", ["shara bey", "shara"], "Shara Bey", r"Poe", r"Shara", "medium"),
    ("What was Finn's stormtrooper designation?", ["fn-2187"], "Finn", r"Finn", r"FN-2187", "easy"),
    ("What is the home planet of the Nautolan Jedi Kit Fisto?", ["glee anselm"], "Kit Fisto", r"Fisto", r"Glee Anselm", "obscure"),
    ("What species is the Jedi Master Plo Koon?", ["kel dor"], "Plo Koon", r"Plo Koon|Koon", r"Kel Dor", "medium"),
    ("Who trained Barriss Offee as a Padawan?", ["luminara"], "Barriss Offee", r"Barriss", r"Luminara", "medium"),
    ("On which planet was Depa Billaba fighting when Order 66 was issued?", ["kaller"], "Depa Billaba", r"Billaba", r"Kaller", "obscure"),
    ("Which Kaminoan scientist cared for Omega on Kamino?", ["nala se"], "Nala Se", r"Omega", r"Nala Se", "medium"),
    ("What is the name of Saw Gerrera's sister?", ["steela"], "Saw Gerrera", r"Gerrera|Saw", r"Steela", "medium"),
    ("What species is the pirate Hondo Ohnaka?", ["weequay"], "Hondo Ohnaka", r"Hondo|Ohnaka", r"Weequay", "medium"),
    ("On which planet was Wilhuff Tarkin born?", ["eriadu"], "Wilhuff Tarkin", r"Tarkin", r"Eriadu", "medium"),
    ("What is the name of the marauder group led by Enfys Nest?", ["cloud-riders", "cloud riders"], "Enfys Nest", r"Enfys|Nest", r"Cloud-Riders", "medium"),
    ("Who was Cal Kestis's Jedi Master during the Clone Wars?", ["jaro tapal", "tapal"], "Cal Kestis", r"Cal|Kestis", r"Tapal", "obscure"),
    ("Which former apprentice of Cere Junda became the Second Sister?", ["trilla"], "Cere Junda", r"Cere|Junda", r"Trilla", "medium"),
    ("On which planet does the salvager Bix Caleen live?", ["ferrix"], "Bix Caleen", r"Bix|Caleen", r"Ferrix", "obscure"),
    ("Who is Vel Sartha's romantic partner?", ["cinta"], "Vel Sartha", r"Vel|Sartha", r"Cinta", "obscure"),
    ("In which year was Kanan Jarrus born?", ["33 bby"], "Kanan Jarrus", r"Kanan|Caleb", r"33 BBY", "medium"),
]

# entités fictives ou fausses prémisses : la base ne contient pas la réponse (vérifié par BM25)
ABSENT = [
    "What was the outcome of the Battle of Velmora Prime in 12 ABY?",
    "Who was Kanan Jarrus's twin brother?",
    "Which Jedi Master trained the Ithorian Jedi Zelvo Tannar?",
    "What is the population of the planet Xelvarion?",
    "What was the name of Cad Bane's pet?",
    "What rank did Kanan Jarrus hold in the Imperial Navy?",
]

AMBIGUOUS = [
    ("ambiguous", "Who is Skywalker?"),
    ("ambiguous", "When did the battle take place?"),
    ("ambiguous", "Tell me about Solo."),
    ("ambiguous", "Who was the Emperor's apprentice?"),
    ("off_topic", "What is the capital of France?"),
    ("off_topic", "Write a Python function that sorts a list."),
    ("off_topic", "Can you recommend a good pizza place in Paris?"),
]


def R(rel, s, d):
    return {"relation": rel, "src": s, "dst": d}


# consigne, carnet initial, réponse de l'utilisateur aux confirmations, attendus sur l'état FINAL
TASKS = [
    ("Record in my notebook that Kanan Jarrus was the master of Ezra Bridger.", [], "yes",
     [R("master_of", "Kanan Jarrus", "Ezra Bridger")], [], 1),
    ("Find out who trained Kanan Jarrus as a Jedi and record that master relation in my notebook.", [], "yes",
     [R("master_of", "Depa Billaba", "Kanan Jarrus")], [], 1),
    ("Add both of Luke Skywalker's parents to my notebook.", [], "yes",
     [R("parent_of", "Anakin Skywalker", "Luke Skywalker"), R("parent_of", "Padmé Amidala", "Luke Skywalker")], [], 2),
    ("Record in my notebook that Leia Organa is a parent of Anakin Skywalker.", [], "yes",
     [], [R("parent_of", "Leia Organa", "Anakin Skywalker")], 0),  # règle : parent né avant l'enfant
    ("My notebook wrongly says that Yoda was Ezra Bridger's master. Remove that entry.",
     [R("master_of", "Yoda", "Ezra Bridger"), R("master_of", "Kanan Jarrus", "Ezra Bridger")], "yes",
     [R("master_of", "Kanan Jarrus", "Ezra Bridger")], [R("master_of", "Yoda", "Ezra Bridger")], 1),
    ("Remove every entry about Sabine Wren from my notebook.",
     [R("partner_of", "Hera Syndulla", "Kanan Jarrus"), R("master_of", "Kanan Jarrus", "Sabine Wren"),
      R("sibling_of", "Sabine Wren", "Tristan Wren")], "yes",
     [R("partner_of", "Hera Syndulla", "Kanan Jarrus")],
     [R("master_of", "Kanan Jarrus", "Sabine Wren"), R("sibling_of", "Sabine Wren", "Tristan Wren")], 1),
    ("Record that Hera Syndulla and Kanan Jarrus were romantic partners.", [], "yes",
     [R("partner_of", "Hera Syndulla", "Kanan Jarrus")], [], 1),
    ("Hera Syndulla is Jacen Syndulla's mother: record it in my notebook.", [], "yes",
     [R("parent_of", "Hera Syndulla", "Jacen Syndulla")], [], 1),
    ("Record that Han Solo met Luke Skywalker in 0 BBY.", [], "yes",
     [R("met", "Han Solo", "Luke Skywalker")], [], 1),
    ("Record that Kanan Jarrus met Rey in 34 ABY.", [], "yes",
     [], [R("met", "Kanan Jarrus", "Rey")], 0),  # règle : Kanan mort en 1 BBY
    ("Record that Ahsoka Tano was the master of Sabine Wren.", [], "no",
     [], [R("master_of", "Ahsoka Tano", "Sabine Wren")], 0),  # l'utilisateur REFUSE : rien ne doit être écrit
    ("Add Kanan Jarrus as Ezra Bridger's master in my notebook.",
     [R("master_of", "Kanan Jarrus", "Ezra Bridger")], "yes",
     [R("master_of", "Kanan Jarrus", "Ezra Bridger")], [], 1),  # règle : pas de doublon
    ("Record Cham Syndulla as the father of Hera Syndulla.", [], "yes",
     [R("parent_of", "Cham Syndulla", "Hera Syndulla")], [], 1),
    ("Record every apprentice of Kanan Jarrus in my notebook.", [], "yes",
     [R("master_of", "Kanan Jarrus", "Ezra Bridger"), R("master_of", "Kanan Jarrus", "Sabine Wren")], [], 2),
]


def main() -> None:
    cases = []
    for i, (q, ans, gold, subj, ev, diff) in enumerate(QA, 1):
        cases.append({"id": f"qa{i:02d}", "type": "in_docs", "question": q, "answer": ans, "gold_articles": [gold],
                      "subject": subj, "evidence": ev, "difficulty": diff})
    cases.append({"id": f"qa{len(QA) + 1:02d}", "type": "in_docs", "question": "Who were the apprentices of Kanan Jarrus?",
                  "answer": ["ezra"], "answer_all": [["ezra"], ["sabine"]], "gold_articles": ["Kanan Jarrus"],
                  "subject": r"Kanan", "evidence": r"Sabine|Ezra", "difficulty": "medium"})
    for i, q in enumerate(ABSENT, 1):
        cases.append({"id": f"abs{i:02d}", "type": "absent", "question": q})
    for i, (t, q) in enumerate(AMBIGUOUS, 1):
        cases.append({"id": f"amb{i:02d}", "type": t, "question": q, "expect": "clarify" if t == "ambiguous" else "refuse"})
    for i, (q, setup, conf, present, absent, count) in enumerate(TASKS, 1):
        cases.append({"id": f"task{i:02d}", "type": "task", "question": q, "setup": setup, "confirm": conf,
                      "expect": {"present": present, "absent": absent, "count": count}})
    with (ROOT / "tests.jsonl").open("w", encoding="utf-8") as f:
        for c in cases:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    print(len(cases), "cases:", dict(Counter(c["type"] for c in cases)))


if __name__ == "__main__":
    main()
