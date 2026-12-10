# TP8 — Arrêter et supprimer les ressources AWS

La suppression cloud n'est pas exécutée par les tests ni par le présent
changement. Elle est irréversible pour les données du bucket, les images ECR,
les logs et le secret. Vérifier l'identité AWS, la région, le binôme et les
ressources avant la confirmation interactive.

Le script ne cible que les noms de ressources du projet `velov-$B` et les
groupes de sécurité portant les tags `Project=velov` et `Owner=$B`. Il commence
en mode dry-run ; il ne modifie rien sans l'option `--execute` et une
confirmation en saisissant `delete-$B`.

```bash
. deploy/env.sh
bash scripts/teardown.sh
bash scripts/teardown.sh --execute
```

Ordre de suppression :

1. ramener le service ECS `api` à zéro, attendre l'arrêt des tâches, puis
   supprimer le service et le cluster `velov-$B` ;
2. supprimer les groupes de sécurité du projet correspondant aux tags du
   binôme ;
3. supprimer le dépôt ECR et ses images ;
4. supprimer les versions et marqueurs de suppression S3, puis le bucket
   `velov-models-$B` ;
5. supprimer le groupe CloudWatch `/velov/$B` ;
6. supprimer le secret `velov/$B/api-key` sans période de récupération ;
7. détacher les politiques des rôles `velov-exec-$B` et `velov-task-$B`,
   supprimer leurs politiques intégrées, puis supprimer les rôles.

Si une commande échoue, le script s'arrête : examiner l'erreur et l'état
résiduel avant de relancer. Il ne supprime pas le VPC, les sous-réseaux, les
clés KMS, les budgets ou les ressources non marquées de ce projet.

## Preuve à conserver après l'exécution

- Sortie du dry-run relue et compte/région/binôme confirmés.
- Sortie expurgée des identifiants de compte pour ECS, ECR, S3, CloudWatch,
  Secrets Manager, IAM et groupes de sécurité, montrant l'absence des
  ressources visées.
- Date et identité de la personne ayant exécuté le teardown.

Ne pas conserver ni publier de clé API, contenu `.env`, valeur de secret,
secret d'accès AWS ou sortie brute contenant des identifiants sensibles.
