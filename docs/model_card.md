# Model card : velov-availability

Fiche renseignée à partir de `models/metadata.json` et du rejeu S6 du
8 décembre 2026. Les résultats décrivent les données et fenêtres ci-dessous ;
ils ne garantissent pas la même performance sur d'autres périodes ou stations.

## 1. Identité

- Nom / version : `velov-availability` / `0.1.0`.
- Entraîné le : `2026-12-07T23:51:00Z`.
- Algorithme : pipeline de prétraitement avec `OneHotEncoder` pour la station,
  puis `HistGradientBoostingRegressor` (`learning_rate=0.1`,
  `max_iter=200`, `seed=7`).
- Responsables : équipe projet (noms individuels non consignés dans les
  métadonnées).
- Artefacts : `models/model.joblib` et `models/metadata.json`.
- Empreinte SHA-256 du modèle : `dce9625cd6997f48685b49e00cc73d58e7667a975e853179aacf3613ec65218c`.
- Empreinte SHA-256 du CSV de référence : `d8efaead98fd81ae1c1287b406963032b33449ef8a4c445bc274337eec17a293`.
- Runtime déclaré à l'entraînement : Python 3.13.7, scikit-learn 1.9.1,
  pandas 3.0.2, NumPy 2.4.6.
- Version servie par l'API pendant le rejeu : `0.1.0`. Le service MLflow de la
  VM était opérationnel le 8 décembre 2026, mais aucune version
  sous `velov-availability` n'est enregistrée  ; aucun alias `champion` ou
  `challenger` n'est donc confirmé.

## 2. Usage prévu

- Estimer, pour une station Vélo'v, le nombre de vélos disponibles une heure
  après une observation afin d'aider l'exploitation à anticiper les
  déséquilibres et à analyser le service.
- La prédiction est une aide à la décision, pas une garantie de disponibilité
  ni une réservation. Ne pas l'utiliser comme unique fondement d'une décision
  ayant un impact sur une personne.
- La qualité n'est pas établie pour d'autres réseaux, des stations absentes des
  données ou des conditions hors de la plage de référence.

## 3. Données

- Source d'entraînement : `data/velov_history.csv`.
- Période couverte par les métadonnées : du `2026-05-31T22:00:00Z` au
  `2026-08-29T21:00:00Z`.
- Cadre d'entraînement après construction de la cible à H+1 : 43 180
  observations station-heure, dont 36 460 pour l'entraînement et 6 720 pour
  le test.
- Découpage temporel : les 14 derniers jours du jeu pour le test, afin de
  mesurer la généralisation au futur et d'éviter une séparation aléatoire.
- Variables brutes : station, heure, capacité, vélos disponibles,
  température et pluie. Les features dérivées comprennent l'heure et le jour
  locaux, le week-end et le taux d'occupation.
- Limites : le jeu couvre environ trois mois d'été ; il ne démontre pas la
  performance hivernale ni la robustesse aux changements durables de
  capacité, d'usage, de météo ou de population de stations. La distribution
  des entrées doit être réévaluée dans le rapport de dérive.

## 4. Performance

La MAE est exprimée en nombre de vélos. La persistance prédit à H+1 le nombre
observé à l'instant t.

| Évaluation | Fenêtre (UTC) | Comparaisons | MAE modèle | MAE persistance | Gain vs persistance |
|---|---|---:|---:|---:|---:|
| Test temporel d'entraînement | 2026-08-15 21:00 – 2026-08-29 20:00 | 6 720 | 1,345 | 1,879 | 28,4 % |
| Rejeu S6, vérité à t+1 h | 2026-11-28 22:00 – 2026-12-05 21:00 | 3 360 | 1,308 | 1,814 | 27,9 % |

- MAE du modèle en heures de pointe sur le test temporel : 1,427 vélo.
- Le rejeu S6 a envoyé 3 380 observations sans erreur ; 3 360 prédictions
  disposaient d'une vérité à t+1 h.
- Rapport Evidently : [rapport de dérive](../evidence/s6-monitoring/drift-report.html). Le rapport
  est un artefact de dérive à examiner ; le résumé ne consigne pas de verdict
  numérique sur le nombre de features dérivées.
- Critère de qualité : battre la persistance. Une promotion face à un champion
  doit aussi améliorer sa MAE d'au moins 2 % sur exactement la même fenêtre.
  La décision de promotion reste explicite et auditée.

## 5. Contrat d'entrée / sortie

- Entrée : `station_id` entier >= 1 ; `timestamp` ISO 8601 avec fuseau
  (normalisé en UTC) ; `capacity` entier de 1 à 100 ; `bikes_available`
  entier de 0 à `capacity` ; `temperature` de -30 à 50 °C ; `is_raining`
  booléen. Les champs inconnus sont refusés.
- Sortie : `station_id`, `target_timestamp` égal à l'instant d'entrée + 1 h,
  `predicted_bikes` borné entre 0 et la capacité, et `model_version`.
- Les identifiants de stations inconnus ne font pas échouer l'inférence
  (`OneHotEncoder(handle_unknown="ignore")`), mais leur qualité n'est pas
  évaluée ici.

## 6. Risques et limites

- Une dérive de saison, d'usage, de capacité ou de météo peut invalider les
  résultats historiques. Une alerte de dérive déclenche une analyse ; elle ne
  prouve pas à elle seule une baisse de qualité.
- Le pipeline actuel utilise des observations agrégées par station et heure
  avec météo ; il ne collecte ni identifiant d'abonné ni trajet individuel et
  ne traite donc pas de donnée personnelle connue dans ce périmètre.
- Si des trajets d'abonnés entraient dans le pipeline, les traces de
  déplacement pourraient permettre d'identifier des personnes. Leur
  intégration serait suspendue jusqu'à une revue de finalité et de base
  juridique, de minimisation/agrégation, de pseudonymisation, de rétention,
  d'accès et d'impact sur la vie privée ; la présente fiche et l'évaluation
  des risques devraient alors être révisées.
- Pas de réentraînement automatique ni de seuil de dérive automatique
  configuré dans cette livraison.

## 7. Exploitation

- Objectif de service suivi : 95 % des requêtes `POST /v1/predict` en 200 ms
  ou moins. Le runbook de service spécifie également un taux d'erreur inférieur
  à 0,1 % pour les campagnes de charge.
- Surveillance modèle : exécuter `python -m velov.monitor` sur une fenêtre
  rejouée avec les observations t+1 h ; les rapports de dérive et de MAE
  sont produits dans `evidence/s6-monitoring/`. Aucun cron quotidien n'est
  installé sur la VM.
- Procédures de déploiement, alertes, rejeu, rapport et diagnostic :
  [runbook S6](s6-runbook.md).
- Les alias et l'état courant du Model Registry doivent être vérifiés avant
  toute promotion ou livraison.

## 8. Sécurité et confidentialité

- Les routes `/v1/model`, `/v1/predict` et `/v1/predict/batch` exigent
  l'en-tête `X-API-Key`. `/health` et `/ready` restent accessibles sans clé
  pour les contrôles de santé.
- En déploiement ECS, `API_KEY` est injectée depuis AWS Secrets Manager au
  démarrage de la tâche ; elle n'est pas inscrite en clair dans la définition
  de tâche ou l'image.
- Le périmètre actuel et les conditions d'une éventuelle intégration de
  données personnelles sont décrits à la section 6.
