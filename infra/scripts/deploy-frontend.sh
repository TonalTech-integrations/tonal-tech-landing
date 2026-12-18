#!/usr/bin/env bash
# Despliegue del frontend estatico a S3 + CloudFront (spec 010-01).
# Uso: BUCKET=... DISTRIBUTION_ID=... ./infra/scripts/deploy-frontend.sh
set -euo pipefail

: "${BUCKET:?Falta BUCKET (nombre del bucket de despliegue)}"
: "${DISTRIBUTION_ID:?Falta DISTRIBUTION_ID (ID de la distribucion de CloudFront)}"

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OUT_DIR="${ROOT_DIR}/out"

cd "${ROOT_DIR}"

echo "==> Build estatico"
NEXT_PUBLIC_BASE_PATH="${NEXT_PUBLIC_BASE_PATH:-}" pnpm run build

if [[ ! -f "${OUT_DIR}/index.html" ]]; then
  echo "ERROR: no se genero ${OUT_DIR}/index.html" >&2
  exit 1
fi

echo "==> Assets inmutables (_next/static)"
aws s3 sync "${OUT_DIR}/_next/static/" "s3://${BUCKET}/_next/static/" \
  --delete \
  --cache-control "public, max-age=31536000, immutable"

echo "==> Resto del sitio"
aws s3 sync "${OUT_DIR}/" "s3://${BUCKET}/" \
  --delete \
  --exclude "_next/static/*" \
  --cache-control "public, max-age=0, must-revalidate"

echo "==> Invalidacion de CloudFront"
INVALIDATION_ID="$(aws cloudfront create-invalidation \
  --distribution-id "${DISTRIBUTION_ID}" \
  --paths "/*" \
  --query 'Invalidation.Id' \
  --output text)"

echo "Invalidacion creada: ${INVALIDATION_ID}"
echo "Listo: s3://${BUCKET}"
