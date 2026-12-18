#!/usr/bin/env bash
# Revierte el alias live del Lambda a una version anterior (spec 010-07).
#
# Uso:
#   LAMBDA_FUNCTION_NAME=... API_BASE_URL=https://api.example.com \
#     ./infra/scripts/rollback-lambda.sh [version-destino]
#
# Sin argumento toma la version publicada anterior a la que apunta el alias.
# No borra versiones: solo mueve el alias.
set -euo pipefail

: "${LAMBDA_FUNCTION_NAME:?Falta LAMBDA_FUNCTION_NAME}"
: "${API_BASE_URL:?Falta API_BASE_URL}"

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ALIAS_NAME="${ALIAS_NAME:-live}"
ROLLBACK_LOG="${ROLLBACK_LOG:-${ROOT_DIR}/build/rollback-log.tsv}"
HEALTH_TIMEOUT="${HEALTH_TIMEOUT:-60}"

CURRENT_VERSION="$(aws lambda get-alias \
  --function-name "${LAMBDA_FUNCTION_NAME}" \
  --name "${ALIAS_NAME}" \
  --query 'FunctionVersion' \
  --output text)"

if [[ -n "${1:-}" ]]; then
  TARGET_VERSION="$1"
else
  TARGET_VERSION="$(aws lambda list-versions-by-function \
    --function-name "${LAMBDA_FUNCTION_NAME}" \
    --query "Versions[?Version!='\$LATEST' && Version!='${CURRENT_VERSION}'].Version | sort(@) | [-1]" \
    --output text)"
fi

if [[ -z "${TARGET_VERSION}" || "${TARGET_VERSION}" == "None" ]]; then
  echo "ERROR: no hay version anterior a la cual revertir" >&2
  exit 1
fi

if [[ "${TARGET_VERSION}" == "${CURRENT_VERSION}" ]]; then
  echo "ERROR: la version destino es la misma que la actual (${CURRENT_VERSION})" >&2
  exit 1
fi

echo "==> Alias ${ALIAS_NAME}: ${CURRENT_VERSION} -> ${TARGET_VERSION}"
aws lambda update-alias \
  --function-name "${LAMBDA_FUNCTION_NAME}" \
  --name "${ALIAS_NAME}" \
  --function-version "${TARGET_VERSION}" \
  --no-cli-pager > /dev/null

echo "==> Health check: ${API_BASE_URL}/"
STATUS="$(curl -s -o /dev/null -w '%{http_code}' --max-time "${HEALTH_TIMEOUT}" "${API_BASE_URL}/")"

if [[ "${STATUS}" != "200" ]]; then
  echo "ERROR: GET / devolvio ${STATUS} tras el rollback" >&2
  exit 1
fi

ACTOR="${GITHUB_ACTOR:-$(git -C "${ROOT_DIR}" config user.name 2>/dev/null || whoami)}"
mkdir -p "$(dirname "${ROLLBACK_LOG}")"
printf '%s\t%s\t%s\t%s\t%s\n' \
  "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  "lambda" \
  "${CURRENT_VERSION}" \
  "${TARGET_VERSION}" \
  "${ACTOR}" >> "${ROLLBACK_LOG}"

echo "OK: alias ${ALIAS_NAME} en ${TARGET_VERSION}, GET / -> 200"
echo "Registro: ${ROLLBACK_LOG}"
