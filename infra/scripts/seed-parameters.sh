#!/usr/bin/env bash
# Crea o actualiza los parametros SecureString del backend (spec 010-04).
# Los valores se leen de variables de entorno y nunca se imprimen.
#
# Uso:
#   ENVIRONMENT=staging \
#   STRIPE_SECRET_KEY=... STRIPE_WEBHOOK_SECRET=... STRIPE_PRICE_ID=... \
#   JWT_SECRET_KEY=... DATABASE_URL=... \
#   ./infra/scripts/seed-parameters.sh
set -euo pipefail

: "${ENVIRONMENT:?Falta ENVIRONMENT (staging|prod)}"

PREFIX="/tonal-tech/${ENVIRONMENT}"

put_param() {
  local name="$1"
  local value="$2"

  if [[ -z "${value}" ]]; then
    echo "ERROR: valor vacio para ${name}" >&2
    exit 1
  fi

  aws ssm put-parameter \
    --name "${PREFIX}/${name}" \
    --value "${value}" \
    --type SecureString \
    --overwrite \
    --no-cli-pager > /dev/null

  echo "OK: ${PREFIX}/${name}"
}

: "${STRIPE_SECRET_KEY:?Falta STRIPE_SECRET_KEY}"
: "${STRIPE_WEBHOOK_SECRET:?Falta STRIPE_WEBHOOK_SECRET}"
: "${STRIPE_PRICE_ID:?Falta STRIPE_PRICE_ID}"
: "${JWT_SECRET_KEY:?Falta JWT_SECRET_KEY}"
: "${DATABASE_URL:?Falta DATABASE_URL}"

put_param "stripe/secret-key" "${STRIPE_SECRET_KEY}"
put_param "stripe/webhook-secret" "${STRIPE_WEBHOOK_SECRET}"
put_param "stripe/price-id" "${STRIPE_PRICE_ID}"
put_param "jwt/secret-key" "${JWT_SECRET_KEY}"
put_param "database/url" "${DATABASE_URL}"

echo "Listo: parametros de ${ENVIRONMENT} actualizados."
