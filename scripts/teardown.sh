#!/usr/bin/env bash
# Supprime les ressources AWS du binôme créées en TP7 et TP8 (fin de TP8, 10/12).
#
#   source deploy/env.sh
#   ./scripts/teardown.sh                  # dry-run par défaut : affiche sans supprimer
#   ./scripts/teardown.sh --execute        # demande confirmation puis supprime et vérifie
#
# Ordre : ce qui consomme (service, tâches) avant ce dont il dépend (rôles, groupe de sécurité).
# Rejouable : les ressources absentes ou déjà supprimées ne bloquent pas l'exécution.
set -uo pipefail

EXECUTE=0
case "${1:-}" in
  "")
    EXECUTE=0
    ;;
  --execute)
    EXECUTE=1
    ;;
  *)
    echo "Usage: ./scripts/teardown.sh [--execute]" >&2
    exit 2
    ;;
esac

: "${B:?B non défini : sourcer deploy/env.sh}"
: "${AWS_REGION:?AWS_REGION non défini : sourcer deploy/env.sh}"

ACCOUNT="${ACCOUNT:-}"
CLUSTER="velov-$B"
REPO="velov-api-$B"
BUCKET="velov-models-$B"
LOG_GROUP="/velov/$B"
SECRET_NAME="velov/$B/api-key"
PYTHON_BIN="$(command -v python3 || command -v python || true)"
FAILED=0

run() {
  if ((EXECUTE == 0)); then
    printf '[dry-run] %s\n' "$*"
  else
    printf '+ %s\n' "$*"
    "$@" >/dev/null || { echo "  (échec ou déjà supprimé)"; FAILED=1; }
  fi
}

CALLER_ACCOUNT="$(aws sts get-caller-identity --query Account --output text 2>/dev/null || echo "inconnu")"

if ((EXECUTE == 1)); then
  if [[ "$CALLER_ACCOUNT" == "inconnu" ]]; then
    echo "Impossible de déterminer le compte AWS actif." >&2
    exit 1
  fi
  if [[ -n "$ACCOUNT" && "$CALLER_ACCOUNT" != "$ACCOUNT" ]]; then
    echo "Compte AWS inattendu : reçu $CALLER_ACCOUNT, attendu $ACCOUNT" >&2
    exit 1
  fi
  printf 'Compte: %s\nRégion: %s\nBinôme: %s\n' "$CALLER_ACCOUNT" "$AWS_REGION" "$B"
  read -r -p "Pour continuer, saisir delete-${B}: " confirmation
  if [[ "$confirmation" != "delete-${B}" ]]; then
    echo "Confirmation incorrecte ; aucune suppression effectuée." >&2
    exit 1
  fi
else
  printf '[dry-run] Compte: %s | Région: %s | Binôme: %s\n' "$CALLER_ACCOUNT" "$AWS_REGION" "$B"
fi

echo "== Teardown du binôme $B dans $AWS_REGION (compte $CALLER_ACCOUNT) =="

echo "-- ECS : service, définitions de tâche, cluster"
if aws ecs describe-services --cluster "$CLUSTER" --services api \
  --query "services[?status=='ACTIVE'] | [0].serviceName" --output text 2>/dev/null | grep -q "^api$"; then
  run aws ecs update-service --cluster "$CLUSTER" --service api --desired-count 0
  run aws ecs delete-service --cluster "$CLUSTER" --service api --force
  if ((EXECUTE == 1)); then
    aws ecs wait services-inactive --cluster "$CLUSTER" --services api || { echo "  (attente services-inactive incomplète)"; FAILED=1; }
  else
    printf '[dry-run] aws ecs wait services-inactive --cluster %s --services api\n' "$CLUSTER"
  fi
fi

for td in $(aws ecs list-task-definitions --family-prefix "velov-api-$B" \
  --query 'taskDefinitionArns[]' --output text 2>/dev/null); do
  [[ -z "$td" || "$td" == "None" ]] && continue
  run aws ecs deregister-task-definition --task-definition "$td"
  run aws ecs delete-task-definitions --task-definitions "$td"
done

run aws ecs delete-cluster --cluster "$CLUSTER"

echo "-- ECR : dépôt et images"
run aws ecr delete-repository --repository-name "$REPO" --force

echo "-- S3 : versions et marqueurs par lots, puis bucket"
if aws s3api head-bucket --bucket "$BUCKET" 2>/dev/null; then
  if ((EXECUTE == 0)); then
    printf '[dry-run] lister et supprimer versions/delete-markers de s3://%s par lots de 1000\n' "$BUCKET"
  elif [[ -n "$PYTHON_BIN" ]]; then
    if ! "$PYTHON_BIN" - "$BUCKET" <<'PY'
import json
import os
import subprocess
import sys
import tempfile

bucket = sys.argv[1]
listing = subprocess.check_output(
    ["aws", "s3api", "list-object-versions", "--bucket", bucket, "--output", "json"],
    text=True,
)
data = json.loads(listing)
items = data.get("Versions", []) + data.get("DeleteMarkers", [])
objects = [{"Key": obj["Key"], "VersionId": obj["VersionId"]} for obj in items]

deleted = 0
for i in range(0, len(objects), 1000):
    batch = objects[i : i + 1000]
    payload = {"Objects": batch, "Quiet": True}
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", suffix=".json", delete=False
    ) as tmp:
        json.dump(payload, tmp)
        tmp_path = tmp.name
    try:
        subprocess.run(
            [
                "aws",
                "s3api",
                "delete-objects",
                "--bucket",
                bucket,
                "--delete",
                f"file://{tmp_path}",
            ],
            check=True,
        )
        deleted += len(batch)
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)

print(f"  Versions et marqueurs supprimés : {deleted}")
PY
    then
      echo "  (échec lors de la suppression par lots des versions S3)"
      FAILED=1
    fi
  else
    for kind in Versions DeleteMarkers; do
      aws s3api list-object-versions --bucket "$BUCKET" \
        --query "${kind}[].[Key,VersionId]" --output text 2>/dev/null |
        while IFS=$'\t' read -r key vid; do
          [[ -z "$key" || "$key" == "None" || -z "$vid" || "$vid" == "None" ]] && continue
          run aws s3api delete-object --bucket "$BUCKET" --key "$key" --version-id "$vid"
        done
    done
  fi
  run aws s3api delete-bucket --bucket "$BUCKET"
fi

echo "-- Secrets Manager : $SECRET_NAME"
if aws secretsmanager describe-secret --secret-id "$SECRET_NAME" >/dev/null 2>&1; then
  run aws secretsmanager delete-secret --secret-id "$SECRET_NAME" --force-delete-without-recovery
fi

echo "-- IAM : rôles d'exécution et de tâche"
for role in "velov-exec-$B" "velov-task-$B"; do
  aws iam get-role --role-name "$role" >/dev/null 2>&1 || continue
  for p in $(aws iam list-attached-role-policies --role-name "$role" \
    --query 'AttachedPolicies[].PolicyArn' --output text 2>/dev/null); do
    [[ -z "$p" || "$p" == "None" ]] && continue
    run aws iam detach-role-policy --role-name "$role" --policy-arn "$p"
  done
  for p in $(aws iam list-role-policies --role-name "$role" \
    --query 'PolicyNames[]' --output text 2>/dev/null); do
    [[ -z "$p" || "$p" == "None" ]] && continue
    run aws iam delete-role-policy --role-name "$role" --policy-name "$p"
  done
  run aws iam delete-role --role-name "$role"
done

echo "-- CloudWatch Logs"
run aws logs delete-log-group --log-group-name "$LOG_GROUP"

echo "-- Groupes de sécurité (après l'arrêt des tâches)"
SG_IDS="$(aws ec2 describe-security-groups --filters "Name=group-name,Values=velov-api-$B" \
  --query 'SecurityGroups[].GroupId' --output text 2>/dev/null)"
if [[ -n "$SG_IDS" && "$SG_IDS" != "None" ]]; then
  for sg in $SG_IDS; do
    run aws ec2 delete-security-group --group-id "$sg"
  done
fi

TAGGED_SGS="$(aws resourcegroupstaggingapi get-resources \
  --resource-type-filters ec2:security-group \
  --tag-filters "Key=Project,Values=velov" "Key=Owner,Values=$B" \
  --query 'ResourceTagMappingList[].ResourceARN' --output text 2>/dev/null)"
if [[ -n "$TAGGED_SGS" && "$TAGGED_SGS" != "None" ]]; then
  for sg_arn in $TAGGED_SGS; do
    run aws ec2 delete-security-group --group-id "${sg_arn##*/}"
  done
fi

if ((EXECUTE == 0)); then
  echo "== dry-run terminé : relancer avec --execute pour supprimer =="
  exit 0
fi

echo "== Vérification des ressources restantes (Owner=$B et Project=velov) =="
echo "-- Tags Owner=$B :"
aws resourcegroupstaggingapi get-resources --region "$AWS_REGION" \
  --tag-filters "Key=Owner,Values=$B" \
  --query 'ResourceTagMappingList[].ResourceARN' --output text | tr '\t' '\n' | sed '/^$/d'

echo "-- Tags Project=velov et Owner=$B :"
aws resourcegroupstaggingapi get-resources --region "$AWS_REGION" \
  --tag-filters "Key=Project,Values=velov" "Key=Owner,Values=$B" \
  --query 'ResourceTagMappingList[].ResourceARN' --output text | tr '\t' '\n' | sed '/^$/d'

echo "-- Tags Project=velov (tous propriétaires) :"
aws resourcegroupstaggingapi get-resources --region "$AWS_REGION" \
  --tag-filters "Key=Project,Values=velov" \
  --query 'ResourceTagMappingList[].ResourceARN' --output text | tr '\t' '\n' | sed '/^$/d'

echo "-- Rôles IAM préfixés velov- :"
aws iam list-roles --query "Roles[?starts_with(RoleName, 'velov-')].RoleName" --output text | tr '\t' '\n' | sed '/^$/d'

echo "Pensez à vérifier : console Billing, interfaces réseau EC2 (ENI) restantes, et capture dans docs/teardown.png."
exit $FAILED