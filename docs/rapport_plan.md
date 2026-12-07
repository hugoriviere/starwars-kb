# Rapport (4 pages) — plan et brouillon

Les chiffres `{…}` viennent de `results/<stamp>/summary.md`. Ils sont à remplir après le run complet de `python eval.py`.

## 1. Problème et système (≈ 0,75 p)
- **Cas d'usage** : un « enquêteur de relations » Star Wars.
  - Il répond aux questions sur le Canon en citant ses sources.
  - Il tient un carnet de relations (maître/apprenti, parenté, partenaires, rencontres, combats).
  - Le carnet est contrôlé par des règles métier et chaque écriture est confirmée par l'utilisateur.
- **Données** : dump Wookieepedia (CC BY-SA), 132 k passages Canon.
  - Les entités ont des dates de vie et les relations issues des infobox.
  - Les dates sont normalisées (BBY/ABY → années signées).
- **Contraintes** : tout en local, sur un PC portable ARM sans GPU NVIDIA (Ollama CPU, 32 Go de RAM partagée).
  - Ce choix explique l'index numpy plutôt que Qdrant, le reranker ONNX et le court keep_alive.
- **Schéma d'architecture** : question → niveau 0/1/2/3 → recherche (dense / BM25 / RRF / rerank) → boucle d'agent (outils, règles, confirmation) → carnet SQLite + traces JSONL.

## 2. Les quatre niveaux (≈ 1 p)
- **N0** : LLM seul, avec un prompt qui demande de s'abstenir en cas de doute.
- **N1** : RAG dense top-5.
  - Citations [n].
  - Abstention à deux étages :
    - un seuil de similarité calibré sur le jeu de dev (`eval/threshold_calibration.json`) : {seuil}, {FA dev} de fausses abstentions ;
    - puis la consigne d'abstention donnée au LLM.
- **N2** : agent outillé, sans framework.
  - Boucle bornée : 8 appels, 40 k tokens, dernier appel sans outils.
  - 8 outils.
  - Les erreurs d'outil sont renvoyées au modèle.
  - Règles vérifiées dans le code, deux fois (à la proposition et à l'exécution).
  - Confirmation avant écriture ; audit.
  - Encadré : la trace de task01 (4 appels : find_entity ×2 → search_passages → add_relation → confirmation → réponse [1]).
- **N3 (extension)** : recherche hybride BM25 (FTS5) + dense, fusion RRF (k=60), puis rerank par cross-encoder MiniLM-L6 sur 30 candidats.
  - Justification : les noms propres rares (BM25) et la paraphrase (dense) se complètent.

## 3. Protocole d'évaluation (≈ 0,75 p)
- **tests.jsonl** : 65 cas.
  - 38 questions à réponse dans la base (faciles / moyennes / obscures) ;
  - 6 questions absentes, 4 ambiguës, 3 hors sujet ;
  - 14 tâches : ajout, retrait, écritures multiples, violation de règle, refus de l'utilisateur, doublon.
- **Séparation dev / test** : le seuil et les prompts sont réglés sur `eval/questions.json`, jamais sur tests.jsonl.
- **Métriques** (définitions dans le README) :
  - Recall@5 et MRR avec une pertinence vérifiable (regex de preuve + article de référence) ;
  - exactitude par règle et par juge ;
  - fidélité ;
  - abstention et fausse abstention ;
  - précision / refus ;
  - succès des tâches vérifié par l'état final du carnet ;
  - pass^3 (température 0,6) ;
  - tokens, latence.
- **Juge LLM** : température 0, prompts JSON. Il est calibré sur 20 annotations humaines : accord {acc}, κ = {kappa}.

## 4. Résultats (≈ 0,75 p)
- **Tableau 1 : ablation de la recherche.**
  - Lignes : dense, bm25, hybrid, hybrid_rerank.
  - Colonnes : Recall@1/3/5, MRR@10, latence.
- **Tableau 2 : niveaux 0 à 3.**
  - Colonnes : exactitude (règle / juge), fidélité, abstention, fausse abstention, précision/refus, succès des tâches, pass^3, tokens, latence.
- **Lecture attendue, à confirmer par les chiffres** :
  - N0 hallucine sur les faits obscurs ;
  - N1 gagne en exactitude et en fidélité ;
  - N2 seul réalise les tâches ;
  - N3 vs N2 : gain de rappel sur {…}, au prix de {…} ms de latence.
- **Exactitude par difficulté** (easy / medium / obscure).

## 5. Analyse de 5 échecs (≈ 0,5 p)
Pour chaque cas : un extrait de trace, la cause, puis la correction possible ou faite. Pistes déjà repérées :
1. **Données bruitées** : Ahsoka « morte » en 20 BBY ; « Lightsaber » listé comme apprenti de Kanan → une règle de date bloque à tort ou l'agent ajoute du bruit.
2. **Échec de recherche dense** sur un nom rare, rattrapé par BM25 au N3.
3. **Abstention à tort** au N1 (seuil trop haut pour certaines formulations).
4. **Tâche à plusieurs écritures** (task03 / task14) : l'agent s'arrête après la première confirmation.
5. **Question ambiguë** à laquelle le système répond au lieu de demander une précision.

## 6. Limites et suite (≈ 0,25 p)
- Le Canon seul (Legends n'est pas indexé en dense, faute de temps de calcul).
- Un juge de la même famille que le modèle évalué.
- Seulement 3 essais ; la latence est due au CPU.
- La qualité des infobox dépend de Wookieepedia.

---

# Script de la vidéo (3–5 min)

| t | Écran | Voix |
|---|---|---|
| 0:00 | Titre + schéma d'architecture | Le problème, les données, la contrainte « tout en local ». |
| 0:30 | Streamlit, niveau 0 puis 1, sur une question obscure | Le niveau 0 se trompe ou invente ; le niveau 1 répond avec [n] et ouvre les sources. |
| 1:15 | Niveau 1, question absente | Abstention (seuil + consigne). |
| 1:40 | Niveau 3 : « Record that Kanan Jarrus was the master of Ezra Bridger » | Appels d'outils dans la trace, puis carte de confirmation → Confirmer → le carnet se met à jour. |
| 2:30 | « Record that Leia is a parent of Anakin » | La règle bloque l'écriture, l'agent explique pourquoi ; aucune confirmation n'est demandée. |
| 3:00 | Onglet Résultats | Les deux tableaux, le gain du N3 et pass^3. |
| 3:40 | Un échec (trace) | Ce qu'on en apprend. Conclusion. |
