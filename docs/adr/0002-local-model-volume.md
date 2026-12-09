# ADR-0002 : Modele local dans Docker Compose

- Statut : accepte
- Date : 2026-12-09
- Auteurs : equipe projet

## Contexte
Le flux Compose local entraine un modele sur l'hote et le sert depuis le dossier ignore `models/`. Le contexte de build exclut les artefacts du modele, tandis que l'API les attend dans `MODEL_DIR=/app/models`. Le deploiement de production suit une decision S3 distincte dans [ADR-0001](0001-fargate-s3-deployment.md).

## Options envisagees
| Option | Avantages | Inconvenients |
|---|---|---|
| Copier le modele dans l'image API | Image autonome et versionnement conjoint du code et du modele | Image et contexte de build plus volumineux; chaque mise a jour du modele exige un rebuild |
| Monter `models/` dans Compose local | Artefacts generes absents de Git et de l'image; reentrainement sans rebuild des dependances | Le modele doit exister sur l'hote et peut changer independamment de l'image |
| Telecharger les artefacts versionnes depuis S3 en production | Artefacts externes et versionnes | Acces cloud et telechargement au demarrage necessaires |

## Decision
Conserver le montage du volume dans Compose local. Maintenir le flux S3 documente separement pour la production et ne pas inclure les artefacts locaux du modele dans l'image applicative.

## Consequences
- Generer le modele avant de demarrer le conteneur API local.
- Le tag local identifie le code, pas le modele monte; conserver separement les metadonnees et la version du modele.
- Toute evolution de ce choix local doit preserver le flux S3 de production.
