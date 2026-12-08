# ADR-0001 : Déploiement de l'API Vélov' sur ECS Fargate avec chargement du modèle depuis S3

- **Statut :** Accepté
- **Date :** 2026-12-08
- **Contexte :** Déployer l'API FastAPI de prédiction Vélov' (`b10`) sur AWS (`eu-north-1`) avec un budget maîtrisé (100 $) et vérifier ses performances sous charge.

## Décisions
1. **Compute serverless (ECS Fargate `512` CPU / `1024` MiB RAM) :** Choisi plutôt qu'une instance EC2 gérée manuellement afin de réduire la maintenance tout en gardant un coût contenu.
2. **Chargement du modèle depuis S3 au démarrage (`MODEL_URI=s3://velov-models-b10/models/v5`) :** Les artefacts sont téléchargés au démarrage du conteneur plutôt que figés dans l'image Docker (`velov-api-b10:a6c91e4`). Les fichiers `model.joblib` et `metadata.json` attendus par `load_model()` sont placés directement sous `models/v5/` (en complément des artefacts MLflow sous `models/v5/model/`).
3. **Accès direct sans ALB ni NAT Gateway :** Tâche Fargate en sous-réseau public (`assignPublicIp=ENABLED`) avec un groupe de sécurité autorisant le port `8000` uniquement depuis l'IP publique courante (`/32`), afin d'éviter le coût d'un ALB et d'un NAT Gateway.

## Conséquences
- **Positif :**
  - Coût faible en phase de test/veille, surtout en ramenant `desiredCount` à `0` hors utilisation.
  - Latence maîtrisée sous charge légère (`10` utilisateurs Locust : `12,18 req/s`, `p50 = 50 ms`, `p95 = 61 ms`, `0 %` d'erreur).
  - Possibilité de mettre à jour le préfixe S3 / la définition de tâche sans reconstruire l'image Docker.
- **Négatif :**
  - Un nouveau déploiement ECS (`--force-new-deployment`) est requis pour qu'une tâche télécharge de nouveaux fichiers S3.
  - L'IP publique change lorsqu'une nouvelle tâche démarre (ex. passage de `16.171.142.86` à `16.170.202.235`), et la règle `/32` du security group doit suivre l'IP du poste client.
  - Pas de TLS/HTTPS natif ni de haute disponibilité multi-tâches derrière un load balancer dans cette configuration économique.
