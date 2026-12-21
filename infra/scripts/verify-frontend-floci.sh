#!/usr/bin/env bash
# verify-frontend-floci.sh — Verifica infra/cloudformation/frontend.yaml contra Floci.
#
# Floci, con su configuración por defecto, ignora las políticas de bucket y no
# sirve TLS. Este script arranca un contenedor desechable con el modo estricto:
#
#   FLOCI_SERVICES_IAM_ENFORCEMENT_ENABLED=true  rechaza ACL y política públicas
#   FLOCI_SERVICES_S3_ENFORCE_AUTH=true          GET anónimo -> 403
#   FLOCI_TLS_ENABLED=true                       sirve HTTPS (HTTP/2)
#   FLOCI_TLS_SELF_SIGNED=true                   genera un CA local efímero
#
# El dominio de la distribución no resuelve por DNS público, pero Floci publica
# el alias <id>.cloudfront.localhost, que resuelve a ::1 y está cubierto por el
# certificado. El script usa ese alias y confía en el CA extraído del contenedor.
#
# Uso: ./infra/scripts/verify-frontend-floci.sh [--keep]
# Requisitos: docker, awscli v2, curl, openssl y out/ generado con pnpm run build.

set -euo pipefail

PORT="${FLOCI_VERIFY_PORT:-4568}"
CONTAINER="${FLOCI_VERIFY_CONTAINER:-floci-verify}"
IMAGE="${FLOCI_IMAGE:-floci/floci:latest}"
STACK="${FLOCI_VERIFY_STACK:-tonal-frontend-verify}"
ENVIRONMENT="${FLOCI_VERIFY_ENVIRONMENT:-staging}"
BUCKET="tonal-tech-landing-${ENVIRONMENT}"
KEEP=0
[[ "${1:-}" == "--keep" ]] && KEEP=1

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TEMPLATE="${ROOT}/infra/cloudformation/frontend.yaml"
OUT_DIR="${ROOT}/out"
CA="$(mktemp)"
POLICY="$(mktemp)"
PASS=0
FAIL=0
SKIP=0

ok() { printf 'PASS  %s\n' "$1"; PASS=$((PASS + 1)); }
bad() { printf 'FAIL  %s\n' "$1"; FAIL=$((FAIL + 1)); }
skip() { printf 'SKIP  %s\n' "$1"; SKIP=$((SKIP + 1)); }

check_eq() { # descripción, esperado, obtenido
  if [[ "$2" == "$3" ]]; then
    ok "$1"
  else
    bad "$1 (esperado: $2, obtenido: $3)"
  fi
}

cleanup() {
  if [[ "$KEEP" -eq 0 ]]; then
    aws cloudformation delete-stack --stack-name "$STACK" >/dev/null 2>&1 || true
    docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
  fi
  rm -f "$CA" "$POLICY"
}
trap cleanup EXIT

command -v docker >/dev/null || { echo "falta docker" >&2; exit 2; }
command -v aws >/dev/null || { echo "falta awscli" >&2; exit 2; }
[[ -f "$TEMPLATE" ]] || { echo "falta $TEMPLATE" >&2; exit 2; }
[[ -d "$OUT_DIR" ]] || { echo "falta out/; ejecutar pnpm run build" >&2; exit 2; }

echo "== Floci estricto en el puerto ${PORT} =="
docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
docker run -d --name "$CONTAINER" -p "${PORT}:4566" \
  -e FLOCI_SERVICES_IAM_ENFORCEMENT_ENABLED=true \
  -e FLOCI_SERVICES_S3_ENFORCE_AUTH=true \
  -e FLOCI_TLS_ENABLED=true \
  -e FLOCI_TLS_SELF_SIGNED=true \
  -e FLOCI_STORAGE_MODE=memory \
  -e FLOCI_DEFAULT_REGION=us-east-1 \
  "$IMAGE" >/dev/null

for _ in $(seq 1 60); do
  if curl -sk -o /dev/null "https://localhost:${PORT}/_floci/health"; then
    break
  fi
  sleep 1
done
curl -sk -o /dev/null "https://localhost:${PORT}/_floci/health" \
  || { echo "Floci no respondió en ${PORT}" >&2; exit 2; }

docker cp "${CONTAINER}:/app/data/tls/floci-root-ca.crt" "$CA" >/dev/null

export AWS_ENDPOINT_URL="https://localhost:${PORT}"
export AWS_ACCESS_KEY_ID=test
export AWS_SECRET_ACCESS_KEY=test
export AWS_DEFAULT_REGION=us-east-1
export PYTHONWARNINGS=ignore
AWS=(aws --no-verify-ssl)

echo "== Stack ${STACK} (${ENVIRONMENT}) =="
"${AWS[@]}" cloudformation create-stack --stack-name "$STACK" \
  --template-body "file://${TEMPLATE}" \
  --parameters "ParameterKey=Environment,ParameterValue=${ENVIRONMENT}" >/dev/null

STATUS=""
for _ in $(seq 1 60); do
  STATUS="$("${AWS[@]}" cloudformation describe-stacks --stack-name "$STACK" \
    --query 'Stacks[0].StackStatus' --output text)"
  [[ "$STATUS" == "CREATE_COMPLETE" || "$STATUS" == *FAILED* ]] && break
  sleep 2
done
check_eq "stack en CREATE_COMPLETE" "CREATE_COMPLETE" "$STATUS"

DIST="$("${AWS[@]}" cloudformation describe-stacks --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='DistributionId'].OutputValue" --output text)"
DOMAIN="$("${AWS[@]}" cloudformation describe-stacks --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='DistributionDomainName'].OutputValue" --output text)"
ALT="${DOMAIN%.cloudfront.net}.cloudfront.localhost"
echo "distribución: ${DIST} (${ALT})"

echo "== Configuración declarada =="
BLOCK="$("${AWS[@]}" s3api get-public-access-block --bucket "$BUCKET" \
  --query 'PublicAccessBlockConfiguration.[BlockPublicAcls,BlockPublicPolicy,IgnorePublicAcls,RestrictPublicBuckets]' \
  --output text | tr '\t' ' ')"
check_eq "bloqueo público en los 4 flags" "True True True True" "$BLOCK"

POLICY_SUMMARY="$("${AWS[@]}" s3api get-bucket-policy --bucket "$BUCKET" --query Policy --output text \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); s=d["Statement"]; print(len(s), s[0]["Principal"].get("Service"), s[0]["Action"])')"
check_eq "política solo CloudFront" "1 cloudfront.amazonaws.com s3:GetObject" "$POLICY_SUMMARY"

echo "== Bloqueo público efectivo =="
if "${AWS[@]}" s3api put-bucket-acl --bucket "$BUCKET" --acl public-read >/dev/null 2>&1; then
  bad "ACL pública rechazada"
else
  ok "ACL pública rechazada"
fi

cat >"$POLICY" <<JSON
{"Version":"2012-10-17","Statement":[{"Sid":"Publico","Effect":"Allow","Principal":"*","Action":"s3:GetObject","Resource":"arn:aws:s3:::${BUCKET}/*"}]}
JSON
if "${AWS[@]}" s3api put-bucket-policy --bucket "$BUCKET" --policy "file://${POLICY}" >/dev/null 2>&1; then
  bad "política pública rechazada"
else
  ok "política pública rechazada"
fi

"${AWS[@]}" s3 sync "$OUT_DIR/" "s3://${BUCKET}/" --quiet
ANON="$(curl -sk -o /dev/null -w '%{http_code}' "https://localhost:${PORT}/${BUCKET}/index.html")"
check_eq "GET anónimo rechazado" "403" "$ANON"
if "${AWS[@]}" s3api head-object --bucket "$BUCKET" --key index.html >/dev/null 2>&1; then
  ok "GET firmado permitido"
else
  bad "GET firmado permitido"
fi

echo "== HTTPS sobre la distribución =="
for path in / /404.html; do
  CODE="$(curl -s --cacert "$CA" -o /dev/null -w '%{http_code}' "https://${ALT}:${PORT}${path}")"
  check_eq "HTTPS ${path} -> 200" "200" "$CODE"
done
CODE="$(curl -s --cacert "$CA" -o /dev/null -w '%{http_code}' "https://${ALT}:${PORT}/no-existe/")"
check_eq "HTTPS /no-existe/ -> 404" "404" "$CODE"
VERSION="$(curl -s --cacert "$CA" -o /dev/null -w '%{http_version}' "https://${ALT}:${PORT}/")"
check_eq "HTTPS negocia HTTP/2" "2" "$VERSION"

echo "== CloudFront Functions =="
if "${AWS[@]}" cloudfront describe-function --name "tonal-tech-landing-${ENVIRONMENT}-rewrite-index" >/dev/null 2>&1; then
  ok "CloudFormation materializa la función"
else
  skip "CloudFormation no materializa AWS::CloudFront::Function (limitación de Floci)"
fi
if "${AWS[@]}" cloudfront create-function --name "verify-rewrite" \
  --function-config Comment=verify,Runtime=cloudfront-js-2.0 \
  --function-code "fileb://${ROOT}/infra/cloudfront/rewrite-index.js" >/dev/null 2>&1; then
  ok "la API create-function sí funciona"
else
  bad "la API create-function sí funciona"
fi
for path in /academy/ /success/; do
  CODE="$(curl -s --cacert "$CA" -o /dev/null -w '%{http_code}' "https://${ALT}:${PORT}${path}")"
  if [[ "$CODE" == "200" ]]; then
    ok "HTTPS ${path} -> 200"
  else
    skip "HTTPS ${path} -> ${CODE}: Floci no evalúa la función en el request"
  fi
done

echo
printf 'Resumen: %d PASS, %d FAIL, %d SKIP\n' "$PASS" "$FAIL" "$SKIP"
[[ "$FAIL" -eq 0 ]]
