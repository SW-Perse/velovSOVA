# ADR-0004 : Authentification, et protéger les routes métier avec une clé API

- Statut : accepté
- Date : 2026-12-10
- Auteurs : équipe projet

## Contexte

Le service ECS Fargate expose des routes de prédiction et des métadonnées de
modèle. Ces routes doivent être réservées aux clients autorisés sans empêcher
les sondes ECS et d'exploitation de contrôler l'état du processus et du modèle.
La clé ne doit pas être committée ni stockée en clair dans la définition de
tâche.

## Options envisagées

| Option | Avantages | Inconvénients |
|---|---|---|
| Routes métier publiques | Aucun changement client | N'autorise pas de contrôle d'accès |
| Clé API dans une variable d'environnement en clair dans la définition ECS | Mise en place simple | Visible dans la configuration de déploiement |
| Clé API injectée depuis un stockage | Sépare le secret de l'image et de la définition ECS | Nécessite un droit IAM de lecture et une rotation opérationnelle |
| OAuth2 / OIDC | Identité, portée et révocation par utilisateur ou client | Serveur d'autorisation, cycle de jetons et configuration supplémentaires |
| mTLS | Authentification mutuelle forte entre services maîtrisés | Gestion et rotation des certificats ; moins adaptée aux clients non gérés |

### Stockage du secret

| Option | Avantages | Inconvénients |
|---|---|---|
| AWS Secrets Manager | Service dédié aux secrets, versions et mécanisme de rotation | Coût et droits IAM à gérer |
| Systems Manager Parameter Store (`SecureString`) | Stockage chiffré et coût généralement plus faible | Gestion du cycle de vie moins spécialisée |

## Décision

Les routes `/v1/model`, `/v1/predict` et `/v1/predict/batch` exigent
`X-API-Key`. La comparaison est constante dans le temps. `/health` et `/ready`
restent publiques pour les sondes. La clé de déploiement est stockée dans AWS Secrets
Manager puis injectée dans ECS sous `API_KEY` par le rôle d'exécution ; 
le rôle d'exécution ne peut lire que l'ARN du secret de ce déploiement. 
Le rôle de tâche garde uniquement les permissions S3 nécessaires au chargement du modèle.

## Conséquences

- Les clients techniques (Locust, clients locaux...) doivent fournir la clé via 
  leur environnement. La rotation doit être coordonnée avec eux.
- Une rotation exige de mettre à jour le secret puis de remplacer les tâches ECS
  afin qu'elles chargent la nouvelle valeur.
- La clé reste un secret partagé : les journaux, tickets et preuves ne doivent
  jamais en contenir la valeur.
- La définition de tâche contient une référence au secret, jamais sa valeur.
- Les routes de santé restent utilisables sans authentification ; les autres
  routes et `/metrics` doivent être protégés par le réseau de déploiement.
- Les tests de contrat vérifient les clés absente, invalide et valide.

## Ce qui ferait changer d'avis

L'arrivée d'utilisateurs finaux ou de plusieurs clients nécessitant des droits
et révocations indépendants ferait préférer OAuth2/OIDC. Pour un client mobile,
une clé statique intégrée à l'application serait extractible ; nous
réévaluerions OAuth2/OIDC avec PKCE et une authentification par utilisateur.
mTLS serait envisagé pour des clients techniques gérés avec un cycle de vie de
certificats maîtrisé. Une exigence de rotation automatisée ou de gestion
centralisée différente pourrait aussi justifier de réévaluer Secrets Manager
face à Parameter Store.
