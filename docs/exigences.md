# Exigences du système velov-availability

Cette matrice consolide les exigences EX-01 à EX-21 introduites dans les
supports S1–S6 et TP1–TP6. Les niveaux Must, Should et Stretch propres à un
exercice restent dans son énoncé ; cette liste contient les exigences
numérotées communes au projet.

Une exigence est vérifiable : la colonne « Vérification » indique une preuve
attendue, pas nécessairement une preuve déjà produite pour chaque livraison.

| ID | Exigence | Vérification / preuve attendue | Introduite |
|---|---|---|---|
| EX-01 | Une entrée invalide renvoie une erreur 4xx, jamais un 500. | Tests de contrat sur champs manquants/inconnus, bornes, timestamp sans fuseau et valeurs non finies ; réponse 422 sérialisable. | S1 |
| EX-02 | `/ready` reflète la capacité réelle à prédire. | `/ready` répond 503 si le modèle n'est pas chargé ou si son empreinte est invalide ; le HEALTHCHECK Docker utilise `/ready`. | S1, S2 |
| EX-03 | Chaque prédiction indique la version du modèle qui l'a produite. | Vérifier le champ `model_version` dans la réponse API. | S1 |
| EX-04 | Le service démarre depuis un clone propre en suivant la procédure documentée. | Un autre binôme suit le README : lancement Python puis `docker compose up`. | S1, S2 |
| EX-05 | Le modèle justifie sa complexité face à la baseline de persistance. | La MAE du modèle est inférieure à celle de la persistance sur un test temporel ; résultat dans `metadata.json` et test de qualité. | S1, S4 |
| EX-06 | Aucun secret n'est présent dans le dépôt ni dans l'image. | `.env` ignoré par Git ; inspection de l'historique, `docker history` et `docker inspect` ; scan de secrets en CI. | S2, S4 |
| EX-07 | Les erreurs importantes sont visibles dans les logs. | Provoquer un modèle non chargé ou une base indisponible et vérifier que la cause apparaît dans les logs de l'application/conteneur. | S1, S2 |
| EX-08 | Chaque prédiction est traçable : entrées, sortie, version et instant UTC. | Vérifier l'enregistrement de la requête et de la prédiction correspondante dans PostgreSQL. | S2 |
| EX-09 | Un autre binôme peut exploiter le service avec le README et le runbook. | Revue croisée : démarrer, vérifier la santé, arrêter et diagnostiquer `/ready` en 503 sans aide. | S2 |
| EX-10 | Rejouer le pipeline sur une même période ne change pas la table gold. | Rejouer la période et comparer les résultats/hachages de la table gold ; preuve de pipeline TP3. | S3, TP3 |
| EX-11 | Aucune feature n'utilise une information postérieure à l'instant de prédiction. | Test de fuite temporelle (`no_temporal_leakage`) sur les données construites. | S3, TP3 |
| EX-12 | Une table gold qui viole le contrat n'est jamais publiée. | Le contrôle de contrat échoue sur une gold invalide et bloque sa publication (`dbt build`/tests de contrat). | S3, TP3 |
| EX-13 | Le modèle servi est retrouvable jusqu'à son code et ses données. | `GET /v1/model` expose version et run ; le run consigne commit, empreinte des données, paramètres et métriques. | S4 |
| EX-14 | Un modèle n'est promu que s'il bat le champion et la persistance sur la même fenêtre. | Sortie de `velov.promote`, tag de décision et gestion de l'alias `previous-champion` ; comparer des fenêtres identiques. | S4 |
| EX-15 | Rien n'arrive sur `main` sans CI au vert. | Workflow CI vert (lint, tests, scan de secrets, construction d'image) et protection de branche active. | S4 |
| EX-16 | L'API a un SLO de latence écrit et vérifié par un test de charge. | SLO dans le runbook ; CSV Locust et courbe de saturation dans le README avec machine et protocole. | S5 |
| EX-17 | Une optimisation du modèle n'est servie qu'avec son triplet mesuré. | ADR comparant avant/après la précision ou MAE, la taille et la latence. | S5 |
| EX-18 | Le remplacement du modèle suit une stratégie et des critères de retour arrière écrits à l'avance. | Runbook : stratégie, signaux, seuils et commande de rollback. | S5 |
| EX-19 | Le service n'est joignable qu'en HTTPS, par le proxy. | Depuis le poste, port 8000 fermé ; HTTPS `/ready` répond 200 avec le certificat ; `/metrics` répond 404 ; clé privée absente de Git. | S6, TP6 |
| EX-20 | Le SLO d'EX-16 est suivi en continu et une alerte prévient quand il est menacé. | Règles SLI/alertes valides avec `promtool`, alerte vérifiée, tableau de bord versionné et provisionné depuis le dépôt. | S6, TP6 |
| EX-21 | La dérive et l'erreur réelle sont mesurées sur les prédictions journalisées. | Rapport `velov.monitor` commenté, MAE comparée à la persistance sur les vérités à t+1 h et conduite à tenir documentée dans le runbook. | S6, TP6 |
| EX-22 | Les routes métier de prédiction et de métadonnées exigent une clé API valide ; les sondes restent publiques. | Tests : requête sans clé et clé invalide en 401 ; clé valide en 200 ; `/health` et `/ready` accessibles sans clé. | S8, TP8 |
| EX-23 | La clé API n'est pas stockée dans le dépôt ni dans la définition de tâche ECS en clair. | Vérifier `secretsmanager:GetSecretValue` à portée de l'ARN exact et l'injection ECS via `secrets[].valueFrom`. | S8, TP8 |
| EX-24 | Les rôles AWS n'ont que les permissions nécessaires et le bucket refuse le transport non chiffré. | Revue des politiques IAM et de la bucket policy ; `s3:GetObject` limité au préfixe modèles et `s3:ListBucket` au préfixe `models/`. | S8, TP8 |
| EX-25 | Les ressources temporaires du déploiement sont supprimables dans un ordre documenté et vérifiable. | Dry-run puis procédure de suppression ; conserver une preuve de l'état final AWS sans exposer de secrets. | S8, TP8 |

## Conventions associées

- **Horodatage** : les instants sont échangés et stockés en UTC, avec fuseau
  explicite (ISO 8601). Les features calendaires sont calculées en heure locale
  `Europe/Paris`.
- **Versions** : une image est identifiée par la version du modèle et le SHA
  court du commit, jamais par `latest`.

## Suivi et preuves

Chaque rendu indique dans son README les exigences couvertes et les preuves
associées (tests, commandes, captures ou rapports). Les artefacts de rejeu S6
sont conservés sous `evidence/s6-monitoring/`. L'ajout d'une exigence numérotée
après EX-21 doit être fondé sur un support de cours ultérieur.
