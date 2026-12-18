#!/usr/bin/env bash
# Despliega la HTTP API con ruta $default sobre el Lambda del backend (spec 010-03).
# Uso: ENVIRONMENT=staging LAMBDA_FUNCTION_NAME=... ./infra/scripts/deploy-api.sh
set -euo pipefail

: "${ENVIRONMENT:?Falta ENVIRONMENT (staging|prod)}"
: "${LAMBDA_FUNCTION_NAME:?Falta LAMBDA_FUNCTION_NAME}"

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
STACK_NAME="${STACK_NAME:-tonal-tech-api-${ENVIRONMENT}}"

LAMBDA_ARN="$(aws lambda get-function \
  --function-name "${LAMBDA_FUNCTION_NAME}" \
  --query 'Configuration.FunctionArn' \
  --output text)"

echo "==> Lambda: ${LAMBDA_ARN}"

PARAMS=(
  "Environment=${ENVIRONMENT}"
  "LambdaFunctionArn=${LAMBDA_ARN}"
  "LambdaFunctionName=${LAMBDA_FUNCTION_NAME}"
)

if [[ -n "${DOMAIN_NAME:-}" ]]; then
  PARAMS+=("DomainName=${DOMAIN_NAME}")
fi
if [[ -n "${CERTIFICATE_ARN:-}" ]]; then
  PARAMS+=("CertificateArn=${CERTIFICATE_ARN}")
fi
if [[ -n "${HOSTED_ZONE_ID:-}" ]]; then
  PARAMS+=("HostedZoneId=${HOSTED_ZONE_ID}")
fi

echo "==> CloudFormation: ${STACK_NAME}"
aws cloudformation deploy \
  --template-file "${ROOT_DIR}/infra/cloudformation/api.yaml" \
  --stack-name "${STACK_NAME}" \
  --parameter-overrides "${PARAMS[@]}" \
  --capabilities CAPABILITY_IAM

API_ENDPOINT="$(aws cloudformation describe-stacks \
  --stack-name "${STACK_NAME}" \
  --query "Stacks[0].Outputs[?OutputKey=='ApiEndpoint'].OutputValue" \
  --output text)"

echo "==> Smoke test: ${API_ENDPOINT}/"
STATUS="$(curl -s -o /dev/null -w '%{http_code}' "${API_ENDPOINT}/")"

if [[ "${STATUS}" != "200" ]]; then
  echo "ERROR: GET / devolvio ${STATUS}" >&2
  exit 1
fi

echo "OK: GET / -> 200"
echo "API: ${API_ENDPOINT}"
