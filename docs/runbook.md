# Runbook : API velov-availability

> Runbook opérationnel pour une personne d'astreinte qui doit vérifier,
> diagnostiquer ou rétablir le service.

## 1. Vue d'ensemble

L'API prédit le nombre de vélos disponibles dans une station pour l'heure
suivante. Elle charge le modèle local, calcule les features, expose FastAPI et
conserve les prédictions dans PostgreSQL.

Dépendances :

- conteneur `api` et modèle monté depuis `models/` ;
- PostgreSQL (`db`) pour l'écriture des prédictions ;
- Docker Compose et le fichier `.env` local.

## 2. SLO et capacité mesurée

Le SLO de production est : **p95 de latence strictement inférieur à 200 ms et
taux d'erreur strictement inférieur à 0,1 %**, pour `POST /v1/predict`.

La capacité sous le SLO est le débit du dernier palier dont les deux critères
sont respectés :

| Configuration | Capacité sous le SLO | Premier palier hors SLO |
|---|---:|---|
| 1 worker / 1 coeur | 30,31 req/s à 25 utilisateurs | 50 utilisateurs, p95 350 ms |
| 2 workers / 2 coeurs | 30,25 req/s à 25 utilisateurs | 50 utilisateurs, p95 810 ms |

La modification unique 2 workers / 2 coeurs n'a donc pas doublé le débit sous
ce SLO. La mémoire API observée par `docker stats` est passée d'environ 164 MiB
à 316,6 MiB, soit environ 1,93 fois plus.

## 3. Démarrer / arrêter

Configuration de référence :

```powershell
python scripts/compose.py -f docker-compose.yml up -d --build
```

Configuration expérimentale 2 workers / 2 coeurs :

```powershell
python scripts/compose.py -f docker-compose.yml -f compose.workers.yaml up -d --build api
$apiId = (docker compose -f docker-compose.yml -f compose.workers.yaml ps -q api).Trim()
docker update --cpus 2 $apiId
```

Arrêter les services :

```powershell
docker compose -f docker-compose.yml down
```

## 4. Vérifier que tout va bien

```powershell
Invoke-WebRequest http://localhost:8000/health
Invoke-WebRequest http://localhost:8000/ready
docker compose -f docker-compose.yml ps api
docker stats --no-stream velov-api
```

Résultats attendus :

- `/health` répond HTTP 200 avec `{"status":"ok"}` ;
- `/ready` répond HTTP 200 avec `{"status":"ready",...}` ;
- le conteneur `api` est `Up` et `healthy` ;
- le modèle est chargé et la mémoire reste cohérente avec la configuration.

Pour mesurer le SLO avec le protocole TP5 :

```powershell
.\loadtest\paliers.ps1 -HostUrl http://localhost:8000 -ResultsDirectory locust-results\tp5-saturation
```

Le rapport doit conserver le commit, le modèle, la configuration CPU/workers,
la durée, les paliers et les fichiers CSV/HTML bruts.

## 5. Incidents connus et diagnostic

| Symptôme | Diagnostic | Action |
|---|---|---|
| `/ready` renvoie 503 | `docker compose logs api` puis vérifier `models/` et la base | Vérifier le modèle et PostgreSQL, puis redémarrer `api` |
| Le conteneur redémarre en boucle | `docker compose ps api` et `docker compose logs --tail 200 api` | Corriger l'erreur de démarrage avant tout nouveau test |
| p95 supérieur à 200 ms | Rejouer le palier, consulter le rapport Locust et `docker stats --no-stream velov-api` | Identifier le premier palier hors SLO et comparer CPU/mémoire |
| CPU proche de 100 % par coeur ou supérieur à 200 % avec 2 workers | Vérifier `docker inspect` et `docker stats`; le calcul API est saturé | Ne pas conclure à un gain de débit sans une nouvelle campagne complète |
| Débit plafonné avec latence croissante | Vérifier les paliers 50, 100 et 150 utilisateurs, puis les logs PostgreSQL et API | Traiter le composant saturé; conserver les rapports comme preuve |

## 6. Clé API absente, invalide ou compromise

Les routes `/v1/model`, `/v1/predict` et `/v1/predict/batch` exigent
`X-API-Key`. `/health` et `/ready` restent publiques. Une réponse 401 indique
une clé absente ou invalide ; une clé divulguée doit être considérée comme
compromise et rotatée, même si aucun usage abusif n'est constaté. Ne jamais
copier sa valeur dans les journaux, tickets ou preuves.

### Clé divulguée en clair ou suspectée compromise

- **Symptômes :** des clients reçoivent des 401 après une rotation, ou une clé
  apparaît dans un commit, un journal ou un terminal partagé.
- **Diagnostic :** vérifier `/health` et `/ready`, `docker compose ps api`,
  puis `docker compose logs --tail 100 api`. Vérifier que `.env` contient
  `API_KEY` sans afficher son contenu et que le client envoie `X-API-Key`.
- **Actions :** générer une nouvelle valeur aléatoire dans AWS Secret Manager 
  pour `velov/$B/api-key`.
  Remplacer `API_KEY` dans le `.env` ignoré par Git, puis mettre à jour les 
  clients autorisés (par un canal confidentiel si besoin). 
  Redéployer le service, afin que la nouvelle tâche récupère la version valide
  du secret.
  Révoquer toute anienne version inutilisée du secret, et consigner la date, les
  tâches remplacées, et le résultat des tests, sans jamais consigner la valeur.
  Si la clé a été commitée : une rotation seule ne suffit pas. il faut suivre le
  processus de réponse au secret exposé, et vérifier l'historique du dépôt.
- **Vérification :** `/health` et `/ready` répondent 200 sans clé ; les
  requêtes sans clé ou avec l'ancienne clé répondent 401 ; une requête avec la
  nouvelle clé répond 200 via HTTPS. Une requête valide à `/v1/predict` crée
  une ligne de prédiction dans PostgreSQL.
- **Escalade :** prévenir la personne responsable de la VM et les clients
  concernés. Si la clé a été committée ou figure dans des journaux partagés,
  consigner commit, dates et périmètre sans recopier la valeur ; suivre aussi
  la procédure de réponse au secret exposé.

### ECS / AWS Secrets Manager

- **Symptômes :** des clients reçoivent des 401 après une rotation ; ou une
  tâche s'arrête avec `ResourceInitializationError` mentionnant
  `secretsmanager`.
- **Diagnostic :** vérifier l'état des déploiements ECS et la raison d'arrêt
  des tâches ; contrôler que `API_KEY` est dans `secrets[].valueFrom`, et que
  le rôle d'exécution peut lire l'ARN exact du secret. Consulter les logs
  CloudWatch sans afficher la valeur.
- **Action :** publier une nouvelle version du secret `velov/$B/api-key`,
  transmettre la nouvelle valeur aux clients autorisés par un canal
  confidentiel, puis forcer un nouveau déploiement. Créer temporairement la
  valeur hors du dépôt et la supprimer après la rotation :

  ```bash
  set -euo pipefail
  umask 077
  key_file="$(mktemp)"
  trap 'rm -f "$key_file"' EXIT
  openssl rand -hex 32 | tr -d '\r\n' > "$key_file"
  aws secretsmanager put-secret-value \
    --secret-id "velov/$B/api-key" \
    --secret-string "file://$key_file"
  ```

  Mettre à jour le stockage des clients par un canal confidentiel sans
  afficher la valeur. Garder le fichier temporaire privé jusqu'à la fin, puis
  forcer le déploiement et supprimer la copie :

  ```bash
  aws ecs update-service --cluster "velov-$B" --service api \
    --force-new-deployment
  rm -f "$key_file"
  trap - EXIT
  ```

  Les tâches existantes ne rechargent pas le secret : les nouvelles tâches
  doivent démarrer avec la version courante. Mettre à jour les clients depuis
  le canal confidentiel avant de supprimer la copie temporaire.
- **Vérification :** confirmer une tâche saine et `/ready` en 200 ; tester
  sans clé et avec l'ancienne clé (401), puis avec la nouvelle clé (200) via
  HTTPS. Vérifier que la définition de tâche ne contient pas la valeur en
  clair dans `environment`.
- **Escalade :** prévenir le responsable du service et les clients concernés.
  Pour `ResourceInitializationError`, un refus IAM/SCP ou un problème
  Secrets Manager, escalader à l'administrateur du compte AWS. Si la clé a été
  exposée, traiter aussi l'incident comme une fuite de secret et conserver les
  horodatages et journaux utiles sans inclure sa valeur.

Pour les appels locaux et Locust, utiliser uniquement une clé de test, jamais
la clé de production VM ou cloud.

Les mesures brutes de la campagne 2 workers / 2 coeurs sont dans
`evidence/tp5-saturation-w2/` et `evidence/tp5-api-stats-w2.txt`.

## 7. Déployer ou revenir à la configuration de référence

Pour revenir exactement à 1 worker et 1 coeur, sans modifier le modèle ni la
base de données :

```powershell
docker compose -f docker-compose.yml -f compose.workers.yaml down
python scripts/compose.py -f docker-compose.yml up -d --build api
$apiId = (docker compose -f docker-compose.yml ps -q api).Trim()
docker update --cpus 1 $apiId
Invoke-WebRequest http://localhost:8000/health
Invoke-WebRequest http://localhost:8000/ready
```

Vérifier ensuite la commande et la limite :

```powershell
docker inspect --format '{{.HostConfig.NanoCpus}} {{.Config.Cmd}}' $apiId
```

La valeur CPU attendue est `1000000000` et la commande doit contenir
`--workers 1`. Cette procédure ne supprime pas les volumes PostgreSQL ou
MLflow.

## 8. Contacts et escalade

Conserver les rapports Locust, les sorties `docker stats`, le commit et les
logs associés avant toute escalade.
