#!/usr/bin/env bash
# ./deploy.sh             put the API on AWS, or update it
# ./deploy.sh --destroy   remove everything from AWS, including stored cases
#
# Needs: aws (signed in), docker (running), terraform, openssl, curl, and ANTHROPIC_API_KEY.
set -euo pipefail
cd "$(dirname "$0")"

NAME=underwriting-agent
export AWS_REGION="${AWS_REGION:-us-east-1}"
export AWS_DEFAULT_REGION="$AWS_REGION" TF_VAR_aws_region="$AWS_REGION" TF_VAR_project_name="$NAME"
SECRETS=(ANTHROPIC_API_KEY INTAKE_API_KEY OFFICER_API_KEY)

for tool in aws docker terraform openssl curl; do
  command -v "$tool" >/dev/null || { echo "Install $tool first." >&2; exit 1; }
done
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)

if [[ "${1:-}" == "--destroy" ]]; then
  read -rp "Delete $NAME and ALL stored cases from AWS account $ACCOUNT? Type 'delete': " answer
  [[ "$answer" == "delete" ]] || { echo "Nothing deleted."; exit 1; }
  terraform -chdir=terraform init -input=false >/dev/null
  terraform -chdir=terraform destroy -auto-approve
  for s in "${SECRETS[@]}"; do aws ssm delete-parameter --name "/$NAME/$s" 2>/dev/null || true; done
  echo "Removed from AWS."
  exit 0
elif [[ -n "${1:-}" ]]; then
  echo "Usage: ./deploy.sh [--destroy]" >&2; exit 1
fi

docker info >/dev/null 2>&1 || { echo "Start Docker first." >&2; exit 1; }
read -rp "Deploy $NAME to AWS account $ACCOUNT ($AWS_REGION)? [y/N] " answer
[[ "$answer" == [yY] ]] || { echo "Nothing deployed."; exit 1; }

have_secret() { aws ssm get-parameter --name "/$NAME/$1" >/dev/null 2>&1; }
# The value goes through a private temp file, so it never shows up in the process list
put_secret() {
  local f; f=$(mktemp)
  printf '%s' "$2" > "$f"
  aws ssm put-parameter --name "/$NAME/$1" --type SecureString --overwrite --value "file://$f" >/dev/null || { rm -f "$f"; return 1; }
  rm -f "$f"
}

echo "== 1/4 Secrets (AWS Parameter Store, encrypted)"
if [[ -n "${ANTHROPIC_API_KEY:-}" ]]; then
  put_secret ANTHROPIC_API_KEY "$ANTHROPIC_API_KEY"
elif ! have_secret ANTHROPIC_API_KEY; then
  echo "Set ANTHROPIC_API_KEY first." >&2; exit 1
fi
for s in INTAKE_API_KEY OFFICER_API_KEY; do
  have_secret "$s" || put_secret "$s" "$(openssl rand -hex 24)"
done

echo "== 2/4 Image repository"
terraform -chdir=terraform init -input=false >/dev/null
terraform -chdir=terraform apply -auto-approve -target=aws_ecr_repository.app >/dev/null
REPO=$(terraform -chdir=terraform output -raw ecr_repository_url)

echo "== 3/4 Build and push the container"
# A throwaway Docker config: Docker Desktop's Windows login helper can hang inside WSL
DOCKER_CONFIG=$(mktemp -d); export DOCKER_CONFIG
trap 'rm -rf "$DOCKER_CONFIG"' EXIT
export TF_VAR_image_tag="$(date +%Y%m%d%H%M%S)"
aws ecr get-login-password | docker login --username AWS --password-stdin "${REPO%%/*}" >/dev/null
docker build --platform linux/amd64 --provenance=false --sbom=false -t "$REPO:$TF_VAR_image_tag" .
docker push -q "$REPO:$TF_VAR_image_tag"

echo "== 4/4 Tables, permissions, API"
terraform -chdir=terraform apply -auto-approve
URL=$(terraform -chdir=terraform output -raw api_url)

echo "Checking the API (it must refuse a request that has no key)..."
for _ in $(seq 12); do
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 60 -X POST "$URL/cases" \
    -H 'Content-Type: application/json' -d '{"applicant_id":"APP-1001"}' || true)
  [[ "$code" == 401 ]] && break
  sleep 5
done
[[ "$code" == 401 ]] || { echo "The API answered $code, not 401. Logs: aws logs tail /aws/lambda/$NAME" >&2; exit 1; }

cat <<DONE

Deployed: $URL
Try a case:  API_URL=$URL SECRETS_PATH=/$NAME venv/bin/python -m multi_agent.api_demo APP-1003
Take down:   ./deploy.sh --destroy
DONE
