# Estimation et suivi des coûts — Projet Vélov' (`b10`)

## Périmètre et région
- **Région AWS :** `eu-north-1`
- **Service compute :** Amazon ECS Fargate (`512` CPU / `1024` MiB RAM), `desiredCount = 1`, IP publique (`assignPublicIp=ENABLED`, pas d'ALB ni NAT Gateway)[cite: 1]
- **Stockage & artefacts :** Amazon ECR (`velov-api-b10:a6c91e4`), Amazon S3 (`velov-models-b10/models/v5`), CloudWatch Logs (`/velov/b10`, rétention 7 jours)[cite: 1]
- **Gouvernance budgétaire :** Budget de 100 $ configuré avec alertes à 50 %, 80 % et 100 %[cite: 1]

## Ordre de grandeur des coûts (Fargate 0,5 vCPU / 1 GiB RAM)
- **Usage continu 24/7 (~730 h/mois) :** environ 10 $ à 15 $/mois en ordre de grandeur selon le tarif exact `eu-north-1` vCPU + mémoire (hors stockage ECR/S3 et logs).
- **Usage ponctuel TP (quelques heures de tests/démonstration) :** quelques centimes à moins de 1 $ si `desiredCount` est ramené à `0` entre deux sessions.
- **Économies réalisées :** absence de NAT Gateway (~30 $+/mois) et d'ALB dédié, et rétention courte des logs CloudWatch (7 jours).

## Résultats du test de charge Locust
- **Cible :** `http://16.170.202.235:8000/v1/predict`[cite: 1]
- **Paramètres :** `locustfile.py`, `--headless -u 10 -r 2 -t 2m` (1 445 requêtes totales, 0 échec)
- **Métriques observées :**
  - **Débit moyen :** `12,18 req/s`
  - **Latence :** médiane (p50) `50 ms`, moyenne `52,11 ms`, `p95` `61 ms`, `p99` `79 ms`, min `47,04 ms`, max `117,57 ms`
  - **Taux d'erreur :** `0,00 %` (`0` échec, `0` exception)
  - **Temps de traitement API (`x-process-time-ms`) :** ~`26,8 ms` mesuré sur `/v1/predict` (hors latence réseau client-AWS)

## Bonnes pratiques de maîtrise des coûts
- Réduire `desired-count` à `0` (`aws ecs update-service --cluster velov-b10 --service api --desired-count 0`) dès la fin des tests ou démonstrations[cite: 1].
- Garder une rétention courte sur CloudWatch Logs (7 jours) et éviter un NAT Gateway[cite: 1].
