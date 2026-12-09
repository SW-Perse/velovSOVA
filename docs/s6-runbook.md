# Runbook S6 : exploitation et audit

Cette procédure complète le runbook général pour le TP6. Elle déploie le stack
sur la VM Multipass, rejoue une semaine d'observations et produit les preuves
de surveillance. La clé privée TLS reste sur la VM; ne transférer au PC que
`certs/velov.crt`.

## Déployer la version S6

Après publication des changements depuis le PC, dans le terminal de la VM :

```bash
cd ~/velov-mlops
git pull origin tp6
```

Le CSV historique est ignoré par Git. Depuis PowerShell sur le PC, le copier
sur la VM avant l'entraînement :

```powershell
multipass transfer .\data\velov_history.csv velov:/home/ubuntu/velov-mlops/data/velov_history.csv
```

Sur l'hôte VM, préparer l'environnement local de rejeu et de surveillance,
entraîner le modèle avec le même jeu de référence, puis démarrer le stack :

```bash
cd ~/velov-mlops
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e . -r requirements-dev.txt -r requirements-monitoring.txt
python -m velov.train --data data/velov_history.csv --out models
docker compose config --quiet
python scripts/compose.py up -d --build
docker compose ps
```

`requirements-dev.txt` contient la dépendance `mlflow` épinglée, nécessaire
aux modules d'entraînement et de rejeu exécutés sur l'hôte (`velov.replay`
importe `velov.train`). Elle s'installe uniquement dans l'environnement
virtuel de la VM ; MLflow n'est pas ajouté aux dépendances de serving de l'API
ni à son image.

Le fichier `.env` de la VM doit sélectionner
`docker-compose.yml:compose.monitoring.yaml` (`:` comme séparateur sous Linux).
L'entraînement publie `data.path` et le SHA-256 dans les métadonnées. Le monitor
refuse un jeu de référence absent ou dont l'empreinte diffère. Garder le même
CSV sur l'hôte VM; ne pas entraîner depuis la table DuckDB courte pour cette
évaluation.

## Sauvegarde et réinitialisation de PostgreSQL

`init.sql` ne s'applique qu'à un volume PostgreSQL neuf. Si le volume doit être
recréé, sauvegarder d'abord les deux bases PostgreSQL : les prédictions de l'API
et les métadonnées MLflow. Les commandes suivantes créent des dumps privés non
suivis par Git :

```bash
mkdir -p evidence/s6-backup
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' \
  > evidence/s6-backup/velov_db.dump
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d mlflow -Fc' \
  > evidence/s6-backup/mlflow.dump
test -s evidence/s6-backup/velov_db.dump
test -s evidence/s6-backup/mlflow.dump
```

Identifier le volume exact monté sur les données PostgreSQL et vérifier son
label avant toute suppression :

```bash
db_volume="$(docker inspect velov-db --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{.Name}}{{end}}{{end}}')"
test -n "$db_volume"
docker volume inspect "$db_volume" --format '{{.Name}} {{index .Labels "com.docker.compose.volume"}}'
```

Confirmer que le label affiché est `postgres_data`, puis seulement :

```bash
docker compose down
docker volume rm "$db_volume"
python scripts/compose.py up -d --build
```

Cette procédure ne supprime que le volume PostgreSQL. Le volume
`mlflow_artifacts` est distinct et reste en place; ses anciens artefacts peuvent
devenir orphelins après la réinitialisation des métadonnées MLflow. Ne pas
utiliser `docker compose down -v`, qui supprimerait aussi les volumes
Prometheus, Grafana et MLflow.

## Prometheus, Grafana et audit réseau

Vérifier la syntaxe des règles dans le conteneur Prometheus :

```bash
docker compose exec prometheus promtool check rules /etc/prometheus/alerts.yml
```

Le résultat attendu est `SUCCESS`. Vérifier ensuite que la cible API est `UP`,
ouvrir `https://10.97.0.138/grafana/` et confirmer le chargement du tableau
provisionné à quatre panneaux : p95/SLO, SLI, débit des prédictions et erreurs
5xx sur une fenêtre d'une heure.

Prometheus scrape l'API sur le réseau interne Compose (`api:8000` dans
`docker/prometheus/prometheus.yml`). Son interface de diagnostic n'est liée
qu'à `127.0.0.1:9090` sur la VM ; elle ne doit pas être publiée sur l'interface
réseau. Depuis la VM, vérifier la cible avec :

```bash
curl -fsS http://127.0.0.1:9090/api/v1/targets
```

Le seul point d'entrée public est Nginx : les ports 80/443 redirigent ou servent
l'API, et Grafana est disponible sous `/grafana/` derrière ce même proxy.
L'API 8000, Grafana 3000, PostgreSQL 5432, MLflow 5000 et Prometheus 9090 ne
doivent pas être accessibles directement depuis le poste.

Depuis le PC (PowerShell), contrôler la frontière d'accès :

```powershell
Test-NetConnection 10.97.0.138 -Port 8000
Test-NetConnection 10.97.0.138 -Port 3000
Test-NetConnection 10.97.0.138 -Port 5000
Test-NetConnection 10.97.0.138 -Port 5432
Test-NetConnection 10.97.0.138 -Port 9090
Test-NetConnection 10.97.0.138 -Port 80
Test-NetConnection 10.97.0.138 -Port 443
```

Les ports 8000, 3000, 5000, 5432 et 9090 doivent échouer depuis le poste ; 80
et 443 doivent réussir. Vérifier également que HTTP redirige vers HTTPS, que
`/ready` répond 200 avec le certificat, que `/metrics` renvoie 404 par le proxy
et que Grafana est accessible sous `/grafana/`, mais pas sur le port 3000.
`docker compose config` doit montrer uniquement les ports 80/443 du proxy
publiés sur toutes les interfaces ; les ports 5432, 5000 et 9090 sont liés à
`127.0.0.1`, et le port 8000 de l'API ainsi que le port 3000 de Grafana ne sont
pas publiés.

## Rejouer et générer le rapport commenté

Sur l'hôte VM avec l'environnement virtuel activé, lancer le rejeu normal. Il
envoie une observation batch par heure et affiche les bornes UTC de la fenêtre
de prédiction ainsi que l'observation supplémentaire servant de vérité finale :

```bash
python -m velov.replay --url https://10.97.0.138 --cacert certs/velov.crt \
  --data data/velov_history.csv --days 7 --scenario normal
```

Copier les bornes `Période des prédictions UTC` affichées et les passer à
`velov.monitor` (valeurs ISO-8601 avec fuseau). La période `--until` s'arrête à
la dernière prédiction; l'observation suivante est conservée en base comme
vérité à t+1 h. Charger les variables PostgreSQL du `.env` sans les afficher :

```bash
set -a
. ./.env
export DATABASE_URL="postgresql://${POSTGRES_USER}:${POSTGRES_PASSWORD}@127.0.0.1:5432/${POSTGRES_DB}"
set +a
python -m velov.monitor --url https://10.97.0.138 --cacert certs/velov.crt \
  --since "<début UTC imprimé>" --until "<fin UTC imprimée>" \
  --output-dir evidence/s6-monitoring
unset DATABASE_URL
```

Conserver `monitor-summary.md` et `drift-report.html` comme preuves. Le résumé
commente explicitement la MAE du modèle par rapport à la persistance; la dérive
des features n'est pas présentée comme une preuve de baisse de qualité.

## Critères d'acceptation à consigner

- HTTPS/certificat valide, redirection HTTP, port API 8000 fermé et `/metrics`
  masqué par Nginx.
- Seuls les ports 80/443 du proxy sont publiés sur les interfaces réseau ;
  Prometheus scrape `api:8000` sur le réseau Compose, et ses interfaces, MLflow
  et PostgreSQL restent limités à la boucle locale de la VM ou au réseau interne.
- `promtool check rules` réussi; cible API `UP`; SLI et alertes consultables.
- Grafana atteint via HTTPS `/grafana/`, sans port 3000 direct, avec quatre
  panneaux alimentés.
- Rejeu complet sans échec, métriques de MAE calculées sur des vérités à t+1 h,
  rapport de dérive et commentaire conservés.
- Ports exposés et règles de pare-feu consignés ; les ports des services
  internes échouent aux contrôles de connexion depuis le poste.
