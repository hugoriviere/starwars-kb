# Script de la vidéo de démonstration (≈ 4 min 30)

Capture d'écran seule, voix off. La consigne (parcours Texte) demande : **un cas réussi, une abstention, une tâche en
plusieurs étapes avec sa trace, une action validée**. Le script les couvre dans cet ordre, puis ajoute le tableau
des résultats et un échec analysé.

## Préparation (avant d'enregistrer)

1. Lancer l'appli (voir le README) : `backend\.venv\Scripts\streamlit run streamlit_app.py`, navigateur en plein écran, zoom à 110–125 %.
2. Dans la barre latérale :
   - mettre **Notebook = `demo`**, puis cliquer sur **Clear notebook** s'il n'est pas vide ;
   - laisser **Show execution trace** activé.
3. Faire une première question « à blanc » pour charger le modèle en mémoire, puis cliquer sur **New conversation**.
4. **Enregistrer chaque séquence séparément.** Sur notre CPU, une réponse prend de 30 s à 3 min. Au montage, il faut couper l'attente
   ou l'accélérer, en l'annonçant : un petit texte « ×8 » à l'écran suffit. Ne pas cacher la latence, puisque le coût fait partie de l'évaluation.
5. Si une réponse sort mal le jour du tournage (le modèle échantillonne à 0,6), relancer la question : on montre un
   cas réussi, l'échec viendra à la séquence 7.

Les questions ci-dessous ont toutes réussi pendant l'évaluation (`results/20261203_1421`).

---

## 1 · Introduction (0:00 – 0:25)

**À l'écran :** la page d'accueil de l'appli (onglet *Assistant*), puis survol de la barre latérale (choix du niveau 0 à 3, carnet).

**Voix :**
> Voici Star Wars KB, notre projet du mineur IA générative, parcours Texte. C'est un assistant qui répond aux
> questions sur l'univers Star Wars en citant ses sources, et qui tient un carnet de relations entre personnages :
> qui a formé qui, qui est parent de qui. Il est construit en quatre niveaux, du LLM seul jusqu'à un agent avec une
> recherche avancée, et tout tourne en local sur un portable, sans GPU.

## 2 · Cas réussi : niveau 0 contre niveau 1 (0:25 – 1:15)

**À l'écran :**
1. Choisir le **niveau 0**. Taper : `Who is Mon Mothma's husband?`
2. Montrer la réponse (pendant l'éval, le modèle a inventé « Tyden Mothma ») et les métriques : 1 appel, environ 200 tokens.
3. Choisir le **niveau 1**, poser la même question. La réponse attendue est « Perrin Fertha [n] ».
4. Ouvrir l'encart **Sources** et montrer le passage Wookieepedia qui contient le nom.
5. Montrer les métriques : latence et tokens.

**Voix :**
> Au niveau 0, le modèle répond de mémoire, sans document. Sur un fait peu connu, il invente un nom avec beaucoup
> d'assurance : c'est exactement ce que le projet cherche à corriger.
> Au niveau 1, on ajoute le RAG : le système cherche les cinq passages de Wookieepedia les plus proches parmi
> 132 000, et le modèle doit citer chaque affirmation. La bonne réponse est Perrin Fertha, et on peut ouvrir la
> source pour vérifier. Sur notre jeu de test, l'exactitude passe de 16 % à 90 %, pour environ cinq fois plus de tokens.

## 3 · Abstention (1:15 – 1:40)

**À l'écran :** toujours au **niveau 1**, taper : `What is the population of the planet Xelvarion?`
La réponse est immédiate : « I could not find this in the knowledge base ». Montrer **LLM calls = 0** et ouvrir la trace
(étape *retrieval* : la meilleure similarité est sous le seuil).

**Voix :**
> Quand la réponse n'est pas dans la base, le système doit s'abstenir. Ici, aucun passage n'est assez proche :
> sous un seuil de similarité calibré sur un jeu de développement, on ne fait même pas appel au modèle, donc zéro
> token. Quand des passages proches existent mais ne contiennent pas la réponse, c'est la consigne du prompt qui
> fait abstenir le modèle. Résultat : 100 % d'abstention sur les questions absentes.

## 4 · Tâche en plusieurs étapes, avec sa trace et une action validée (1:40 – 3:00)

**À l'écran :**
1. Choisir le **niveau 2**. Montrer que le carnet `demo` est vide.
2. Taper : `Find out who trained Kanan Jarrus as a Jedi and record that master relation in my notebook`
3. Couper l'attente (environ 2 min). Ouvrir la **Trace** et la dérouler lentement : `find_entity` → `get_relations` →
   `search_passages` → `add_relation` ⚠️ refusé par une règle (*rule violated: Depa Billaba was already dead in 1 BBY*) →
   `add_relation` ✍️ avec une date corrigée. Pendant l'éval, ce scénario s'est produit dans les 3 essais du niveau 2.
   S'il n'y a pas de refus le jour du tournage, sauter la phrase sur la règle dans la voix.
4. Montrer l'encadré jaune **Action awaiting your confirmation** : *Add to notebook: Depa Billaba —master_of→ Kanan Jarrus (in 19 BBY)…*
5. Cliquer sur **✅ Confirm**. Montrer l'entrée qui apparaît dans le **carnet**, dans la barre latérale, et la réponse finale avec citation.
6. Montrer les métriques : environ 5 appels au LLM, plusieurs milliers de tokens.

**Voix :**
> Au niveau 2, on passe à un agent outillé. La boucle est écrite à la main, sans framework, et elle est bornée :
> 8 appels au modèle au maximum. L'agent dispose de huit outils, six qui lisent et deux qui écrivent dans le carnet.
> Ici, la demande demande deux choses : trouver le maître de Kanan Jarrus, puis l'enregistrer. Dans la trace, on
> voit chaque étape : l'agent cherche l'entité, lit ses relations, retrouve un passage qui sert de preuve, puis
> propose l'écriture.
> Avant toute écriture, des règles métier sont vérifiées par du code : les deux personnages existent, ils sont
> vivants à la date indiquée, la source les cite tous les deux, et ce n'est pas un doublon. Ici, la première
> tentative est refusée : l'agent a daté la relation en 1 BBY, alors que Depa Billaba était déjà morte. L'erreur lui
> est renvoyée, et il corrige la date. L'écriture est ensuite mise en pause : rien n'est écrit tant que
> l'utilisateur n'a pas confirmé. Je confirme, et l'entrée apparaît dans le carnet.
> Sur nos 84 exécutions de tâches, aucune écriture n'a eu lieu sans confirmation. Le niveau 3, notre extension, est
> le même agent, avec une recherche hybride, BM25 plus dense, reclassée par un cross-encoder.

## 5 · Une demande impossible (3:00 – 3:30)

**À l'écran :** passer au **niveau 3**, taper : `Record that Kanan Jarrus met Rey in 34 ABY.`
La réponse explique que Kanan Jarrus était déjà mort. Ouvrir la trace : dans la plupart des essais, l'agent a lu sa date
de mort et refuse sans appeler `add_relation`. S'il tente quand même l'écriture, l'étape est marquée ⚠️ *rule violated*.
Dans les deux cas, aucun encadré de confirmation n'apparaît et le carnet ne change pas.

**Voix :**
> Et si la demande est impossible ? Kanan Jarrus est mort bien avant 34 ABY. Ici, c'est le niveau 3, avec la recherche
> hybride. L'agent a lu la date de mort et refuse de lui-même. S'il essayait quand même d'écrire, la règle de date
> codée bloquerait l'écriture : le carnet ne peut pas contenir une rencontre avec un mort.

## 6 · Résultats (3:30 – 4:00)

**À l'écran :** onglet **Evaluation results**. Le run `20261203_1421` est sélectionné par défaut. Faire défiler lentement
le tableau de l'ablation de recherche, puis celui des niveaux. On peut aussi montrer le tableau 2 du rapport PDF.

**Voix :**
> Tout est mesuré par une seule commande, python eval.py, sur 65 cas : 38 questions, des questions absentes,
> ambiguës et hors sujet, et 14 tâches répétées trois fois. Le niveau 3 apporte ce qu'on attendait de l'extension :
> le rappel à 5 passe de 97 à 100 %, le succès des tâches de 88 à 93 %, et pass^3 de 79 à 86 %, pour 10 % de tokens
> en plus. Le coût, lui, est réel : un agent consomme sept fois plus de tokens que le RAG.

## 7 · Un échec analysé (4:00 – 4:30)

**À l'écran :** au **niveau 3**, taper : `Which former apprentice of Cere Junda became the Second Sister?`
La réponse est fausse et tourne en rond : « …is the Second Sister ». Ouvrir la trace et montrer la fiche `get_entity` de Cere Junda :
*apprentices: Second Sister, Cal Kestis…*. Si le temps le permet, montrer que le **niveau 1** répond « Trilla Suduri ».

**Voix :**
> Pour finir, un échec. L'agent répond que l'apprentie devenue Second Sister… est la Second Sister. La trace
> explique pourquoi : dans les données structurées, l'apprentie est enregistrée sous son titre d'Inquisitrice, pas
> sous son nom, Trilla Suduri. L'agent fait confiance à cette fiche et ne va pas lire les passages, alors que le RAG
> simple trouve la bonne réponse. La correction serait de résoudre ces alias vers le vrai nom. Cet échec et quatre
> autres sont analysés dans le rapport. Merci de nous avoir suivis !

---

**Durée :** environ 4 min 30 avec les attentes coupées. Si c'est trop long, on peut raccourcir la séquence 5 ou la séquence 7,
mais la séquence 4 doit rester entière : elle couvre à elle seule deux exigences de la consigne (la tâche avec sa trace et l'action validée).
