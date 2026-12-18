#!/usr/bin/env bash
# Restaura un artefacto anterior del frontend e invalida CloudFront (spec 010-07).
#
# Uso:
#   SITE_BUCKET=... CLOUDFRONT_DISTRIBUTION_ID=... \
#     ./infra/scripts/rollback-frontend.sh <sha-anterior>
#
# El artefacto debe existir en s3://<bucket>/releases/<sha>/ (lo crea el
# workflow de despliegue). No borra releases: solo re-sincroniza la raiz.
set -euo pipefail

: "${SITE_BUCKET:?Falta SITE_BUCKET}"
: "${CLOUDFRONT_DISTRIBUTION_ID:?Falta CLOUDFRONT_DISTRIBUTION_ID}"
: "${1:?Falta el sha del release a restaurar}"

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TARGET_SHA="$1"
ROLLBACK_LOG="${ROLLBACK_LOG:-${ROOT_DIR}/build/rollback-log.tsv}"
RELEASE_PREFIX="releases/${TARGET_SHA}"

echo "==> Verificando ${RELEASE_PREFIX} en s3://${SITE_BUCKET}"
if ! aws s3 ls "s3://${SITE_BUCKET}/${RELEASE_PREFIX}/index.html" > /dev/null; then
  echo "ERROR: no existe ${RELEASE_PREFIX}/index.html en el bucket" >&2
  exit 1
fi

echo "==> Restaurando raiz del sitio"
aws s3 sync "s3://${SITE_BUCKET}/${RELEASE_PREFIX}/" "s3://${SITE_BUCKET}/" \
  --delete \
  --exclude "releases/*" \
  --cache-control "public, max-age=0, must-revalidate"

echo "==> Invalidando CloudFront"
INVALIDATION_ID="$(aws cloudfront create-invalidation \
  --distribution-id "${CLOUDFRONT_DISTRIBUTION_ID}" \
  --paths "/*" \
  --query 'Invalidation.Id' \
  --output text)"

ACTOR="${GITHUB_ACTOR:-$(git -C "${ROOT_DIR}" config user.name 2>/dev/null || whoami)}"
mkdir -p "$(dirname "${ROLLBACK_LOG}")"
printf '%s\t%s\t%s\t%s\t%s\n' \
  "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  "frontend" \
  "current" \
  "${TARGET_SHA}" \
  "${ACTOR}" >> "${ROLLBACK_LOG}"

echo "OK: sitio restaurado a ${TARGET_SHA} (invalidacion ${INVALIDATION_ID})"
echo "Registro: ${ROLLBACK_LOG}"
