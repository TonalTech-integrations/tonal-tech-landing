#!/usr/bin/env bash
# verify-backend-floci.sh — Verifica infra/cloudformation/backend.yaml y api.yaml contra Floci.
#
# Floci, con su configuración por defecto, no aplica IAM ni exige autenticación en S3.
# Este script arranca un contenedor desechable con el modo estricto:
#
#   FLOCI_SERVICES_IAM_ENFORCEMENT_ENABLED=true  aplica las políticas de rol
#   FLOCI_SERVICES_S3_ENFORCE_AUTH=true          GET anónimo -> 403
#
# La persistencia entre arranques en frío se comprueba con un PostgreSQL real en
# otro contenedor, porque SQLite en /tmp se pierde al recrear el contenedor del
# Lambda. El Lambda alcanza PostgreSQL por la puerta de enlace del puente docker.
#
# Uso: ./infra/scripts/verify-backend-floci.sh [--keep]
# Requisitos: docker, awscli, curl, zip y el zip del backend ya empaquetado
# (./infra/scripts/package-lambda.sh).

set -euo pipefail

PORT="${FLOCI_VERIFY_PORT:-4569}"
CONTAINER="${FLOCI_VERIFY_CONTAINER:-floci-backend-verify}"
IMAGE="${FLOCI_IMAGE:-floci/floci:latest}"
PG_CONTAINER="${FLOCI_VERIFY_PG_CONTAINER:-tonal-pg-verify}"
PG_IMAGE="${FLOCI_VERIFY_PG_IMAGE:-postgres:16-alpine}"
PG_PORT="${FLOCI_VERIFY_PG_PORT:-55432}"
NETWORK="${FLOCI_VERIFY_NETWORK:-tonal-verify}"
ENVIRONMENT="${FLOCI_VERIFY_ENVIRONMENT:-staging}"
STACK_BACKEND="${FLOCI_VERIFY_STACK_BACKEND:-tonal-backend-verify}"
STACK_API="${FLOCI_VERIFY_STACK_API:-tonal-api-verify}"
FUNCTION="tonal-tech-backend-${ENVIRONMENT}"
CODE_BUCKET="tonal-tech-artifacts-${ENVIRONMENT}"
VIDEOS_BUCKET="tonal-tech-videos-${ENVIRONMENT}"
SITE_ORIGIN="${FLOCI_VERIFY_SITE_ORIGIN:-https://staging.tonal-tech.example}"
KEEP=0
[[ "${1:-}" == "--keep" ]] && KEEP=1
# Floci evalúa ssm:GetParameters contra parameter/* y no contra los ARN
# concretos, así que con IAM estricto deniega la lectura aunque la política del
# rol sea correcta. Con enforcement activo se omiten los contratos HTTP.
IAM_ENFORCE="${FLOCI_VERIFY_IAM_ENFORCEMENT:-true}"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ZIP="${FLOCI_VERIFY_ZIP:-${ROOT}/build/lambda.zip}"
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
    aws cloudformation delete-stack --stack-name "$STACK_API" >/dev/null 2>&1 || true
    aws cloudformation delete-stack --stack-name "$STACK_BACKEND" >/dev/null 2>&1 || true
    docker rm -f "$CONTAINER" "$PG_CONTAINER" >/dev/null 2>&1 || true
    docker network rm "$NETWORK" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

command -v docker >/dev/null || { echo "falta docker" >&2; exit 2; }
command -v aws >/dev/null || { echo "falta awscli" >&2; exit 2; }
command -v zip >/dev/null || { echo "falta zip" >&2; exit 2; }
[[ -f "$ZIP" ]] || { echo "falta ${ZIP}; ejecutar ./infra/scripts/package-lambda.sh" >&2; exit 2; }

echo "== PostgreSQL ${PG_IMAGE} en el puerto ${PG_PORT} =="
docker network create "$NETWORK" >/dev/null 2>&1 || true
docker rm -f "$PG_CONTAINER" >/dev/null 2>&1 || true
docker run -d --name "$PG_CONTAINER" --network "$NETWORK" -p "${PG_PORT}:5432" \
  -e POSTGRES_PASSWORD=postgres \
  -e POSTGRES_DB=tonal_backend \
  "$PG_IMAGE" >/dev/null

for _ in $(seq 1 60); do
  if docker exec "$PG_CONTAINER" pg_isready -U postgres >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
docker exec "$PG_CONTAINER" pg_isready -U postgres >/dev/null 2>&1 \
  || { echo "PostgreSQL no respondió" >&2; exit 2; }

DATABASE_URL="postgresql://postgres:postgres@${PG_CONTAINER}:5432/tonal_backend"
echo "PostgreSQL alcanzable desde el Lambda en ${PG_CONTAINER}:5432"

echo "== Esquema (backend.scripts.init_db) =="
PYTHON_BIN="${PYTHON_BIN:-${ROOT}/.venv/bin/python}"
[[ -x "$PYTHON_BIN" ]] || PYTHON_BIN=python3
(
  cd "$ROOT"
  DATABASE_URL="postgresql://postgres:postgres@localhost:${PG_PORT}/tonal_backend" \
  STRIPE_SECRET_KEY="sk_test_floci" \
  STRIPE_WEBHOOK_SECRET="whsec_floci" \
  STRIPE_PRICE_ID="price_floci" \
  JWT_SECRET_KEY="jwt-floci-secret" \
  AWS_S3_BUCKET="$VIDEOS_BUCKET" \
    "$PYTHON_BIN" -m backend.scripts.init_db
) >/dev/null
ok "esquema creado con init_db"

echo "== Floci estricto en el puerto ${PORT} (IAM enforcement: ${IAM_ENFORCE}) =="
docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
docker run -d --name "$CONTAINER" --network "$NETWORK" -p "${PORT}:4566" \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -e FLOCI_SERVICES_IAM_ENFORCEMENT_ENABLED="${IAM_ENFORCE}" \
  -e FLOCI_SERVICES_S3_ENFORCE_AUTH=true \
  -e FLOCI_STORAGE_MODE=memory \
  -e FLOCI_DEFAULT_REGION=us-east-1 \
  "$IMAGE" >/dev/null

for _ in $(seq 1 60); do
  if curl -s -o /dev/null "http://localhost:${PORT}/_floci/health"; then
    break
  fi
  sleep 1
done
curl -s -o /dev/null "http://localhost:${PORT}/_floci/health" \
  || { echo "Floci no respondió en ${PORT}" >&2; exit 2; }

export AWS_ENDPOINT_URL="http://localhost:${PORT}"
export AWS_ACCESS_KEY_ID=test
export AWS_SECRET_ACCESS_KEY=test
export AWS_DEFAULT_REGION=us-east-1
export PYTHONWARNINGS=ignore
AWS=(aws)

echo "== Parametros SSM (SecureString) =="
ENVIRONMENT="$ENVIRONMENT" \
STRIPE_SECRET_KEY="sk_test_floci" \
STRIPE_WEBHOOK_SECRET="whsec_floci" \
STRIPE_PRICE_ID="price_floci" \
JWT_SECRET_KEY="jwt-floci-secret" \
DATABASE_URL="$DATABASE_URL" \
  "${ROOT}/infra/scripts/seed-parameters.sh" >/dev/null

TYPES="$("${AWS[@]}" ssm describe-parameters \
  --parameter-filters "Key=Name,Option=BeginsWith,Values=/tonal-tech/${ENVIRONMENT}/" \
  --query 'Parameters[].[Name,Type]' --output text | sort | tr '\t' ':' | tr '\n' ' ')"
check_eq "cinco parametros SecureString" \
  "/tonal-tech/${ENVIRONMENT}/database/url:SecureString /tonal-tech/${ENVIRONMENT}/jwt/secret-key:SecureString /tonal-tech/${ENVIRONMENT}/stripe/price-id:SecureString /tonal-tech/${ENVIRONMENT}/stripe/secret-key:SecureString /tonal-tech/${ENVIRONMENT}/stripe/webhook-secret:SecureString " \
  "$TYPES"

echo "== Buckets y artefacto =="
"${AWS[@]}" s3api create-bucket --bucket "$CODE_BUCKET" >/dev/null
"${AWS[@]}" s3api create-bucket --bucket "$VIDEOS_BUCKET" >/dev/null
"${AWS[@]}" s3 cp "$ZIP" "s3://${CODE_BUCKET}/lambda.zip" --quiet
SIZE="$("${AWS[@]}" s3api head-object --bucket "$CODE_BUCKET" --key lambda.zip --query ContentLength --output text)"
check_eq "zip publicado en el bucket de artefactos" "$(stat -c%s "$ZIP")" "$SIZE"

echo "== Stack ${STACK_BACKEND} (${ENVIRONMENT}) =="
"${AWS[@]}" cloudformation create-stack --stack-name "$STACK_BACKEND" \
  --template-body "file://${ROOT}/infra/cloudformation/backend.yaml" \
  --capabilities CAPABILITY_IAM \
  --parameters \
    "ParameterKey=Environment,ParameterValue=${ENVIRONMENT}" \
    "ParameterKey=CodeBucket,ParameterValue=${CODE_BUCKET}" \
    "ParameterKey=VideosBucketName,ParameterValue=${VIDEOS_BUCKET}" \
    "ParameterKey=CorsOrigins,ParameterValue=${SITE_ORIGIN}" \
    "ParameterKey=AppUrl,ParameterValue=${SITE_ORIGIN}" >/dev/null

STATUS=""
for _ in $(seq 1 90); do
  STATUS="$("${AWS[@]}" cloudformation describe-stacks --stack-name "$STACK_BACKEND" \
    --query 'Stacks[0].StackStatus' --output text)"
  [[ "$STATUS" == "CREATE_COMPLETE" || "$STATUS" == *FAILED* || "$STATUS" == *ROLLBACK* ]] && break
  sleep 2
done
check_eq "stack backend en CREATE_COMPLETE" "CREATE_COMPLETE" "$STATUS"

echo "== Alias y rol =="
ALIAS="$("${AWS[@]}" lambda get-alias --function-name "$FUNCTION" --name live \
  --query '[Name,FunctionVersion]' --output text 2>/dev/null || true)"
check_eq "alias live publicado" "live" "${ALIAS%%$'\t'*}"
VERSION="${ALIAS##*$'\t'}"
if [[ "$VERSION" =~ ^[0-9]+$ ]]; then
  ok "alias apunta a una version publicada (${VERSION})"
else
  bad "alias apunta a una version publicada (obtenido: ${VERSION:-vacio})"
fi

POLICY="$("${AWS[@]}" iam get-role-policy --role-name "tonal-tech-backend-${ENVIRONMENT}-role" \
  --policy-name read-own-parameters \
  --query 'PolicyDocument.Statement[0].Resource' --output text 2>/dev/null | tr '\t' '\n' | sort | tr '\n' ' ')"
check_eq "rol limitado a los cinco parametros" \
  "arn:aws:ssm:us-east-1:000000000000:parameter/tonal-tech/${ENVIRONMENT}/database/url arn:aws:ssm:us-east-1:000000000000:parameter/tonal-tech/${ENVIRONMENT}/jwt/secret-key arn:aws:ssm:us-east-1:000000000000:parameter/tonal-tech/${ENVIRONMENT}/stripe/price-id arn:aws:ssm:us-east-1:000000000000:parameter/tonal-tech/${ENVIRONMENT}/stripe/secret-key arn:aws:ssm:us-east-1:000000000000:parameter/tonal-tech/${ENVIRONMENT}/stripe/webhook-secret " \
  "$POLICY"

STATIC="$("${AWS[@]}" lambda get-function-configuration --function-name "$FUNCTION" \
  --query 'Environment.Variables.[AWS_ACCESS_KEY_ID,AWS_SECRET_ACCESS_KEY]' --output text 2>/dev/null | tr '\t' ' ' | xargs)"
check_eq "sin claves estaticas en el entorno" "None None" "$STATIC"

# El Lambda corre en un contenedor y debe alcanzar el SSM de Floci. En AWS real
# el SDK resuelve el endpoint solo; aqui se apunta al contenedor de Floci.
FLOCI_IP="$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$CONTAINER")"
ENV_JSON="$("${AWS[@]}" lambda get-function-configuration --function-name "$FUNCTION" \
  --query 'Environment.Variables' --output json \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); d["AWS_ENDPOINT_URL"]=sys.argv[1]; print(json.dumps({"Variables": d}))' \
    "http://${CONTAINER}:4566")"
"${AWS[@]}" lambda update-function-configuration --function-name "$FUNCTION" \
  --environment "$ENV_JSON" >/dev/null
for _ in $(seq 1 60); do
  STATE="$("${AWS[@]}" lambda get-function-configuration --function-name "$FUNCTION" \
    --query 'LastUpdateStatus' --output text 2>/dev/null || echo "")"
  [[ "$STATE" == "Successful" || -z "$STATE" ]] && break
  sleep 2
done
ok "endpoint de Floci inyectado en el Lambda (${FLOCI_IP})"

echo "== Stack ${STACK_API} (${ENVIRONMENT}) =="
LAMBDA_ARN="$("${AWS[@]}" lambda get-function --function-name "$FUNCTION" \
  --query 'Configuration.FunctionArn' --output text)"
"${AWS[@]}" cloudformation create-stack --stack-name "$STACK_API" \
  --template-body "file://${ROOT}/infra/cloudformation/api.yaml" \
  --parameters \
    "ParameterKey=Environment,ParameterValue=${ENVIRONMENT}" \
    "ParameterKey=LambdaFunctionArn,ParameterValue=${LAMBDA_ARN}" \
    "ParameterKey=LambdaFunctionName,ParameterValue=${FUNCTION}" >/dev/null

STATUS=""
for _ in $(seq 1 90); do
  STATUS="$("${AWS[@]}" cloudformation describe-stacks --stack-name "$STACK_API" \
    --query 'Stacks[0].StackStatus' --output text)"
  [[ "$STATUS" == "CREATE_COMPLETE" || "$STATUS" == *FAILED* || "$STATUS" == *ROLLBACK* ]] && break
  sleep 2
done
check_eq "stack api en CREATE_COMPLETE" "CREATE_COMPLETE" "$STATUS"

API_ID="$("${AWS[@]}" cloudformation describe-stacks --stack-name "$STACK_API" \
  --query "Stacks[0].Outputs[?OutputKey=='ApiId'].OutputValue" --output text)"
API_ENDPOINT="$("${AWS[@]}" cloudformation describe-stacks --stack-name "$STACK_API" \
  --query "Stacks[0].Outputs[?OutputKey=='ApiEndpoint'].OutputValue" --output text)"
# El host de execute-api no resuelve por DNS público; Floci expone la misma API
# por la ruta interna _aws/execute-api.
API_BASE="http://localhost:${PORT}/_aws/execute-api/${API_ID}/\$default"
echo "API: ${API_ENDPOINT} (local: ${API_BASE})"

echo "== Contratos HTTP =="
if [[ "$IAM_ENFORCE" == "true" ]]; then
  skip "contratos HTTP: Floci deniega ssm:GetParameters con IAM estricto (evalua parameter/*)"
  skip "persistencia entre arranques en frio: depende de los contratos HTTP"
else
BODY="$(curl -s --max-time 60 -w '\n%{http_code}' "${API_BASE}/")"
check_eq "GET / -> 200" "200" "$(tail -n1 <<< "$BODY")"
if grep -q '"status":"ok"' <<< "$(sed '$d' <<< "$BODY")"; then
  ok 'GET / devuelve {"status":"ok"}'
else
  bad 'GET / devuelve {"status":"ok"}'
fi

CODE="$(curl -s -o /dev/null -w '%{http_code}' --max-time 60 "${API_BASE}/courses")"
check_eq "GET /courses -> 200" "200" "$CODE"

HEADERS="$(curl -s -o /dev/null -D - --max-time 60 \
  -X OPTIONS \
  -H "Origin: ${SITE_ORIGIN}" \
  -H "Access-Control-Request-Method: GET" \
  "${API_BASE}/courses")"
if grep -qi "access-control-allow-origin" <<< "$HEADERS"; then
  ok "OPTIONS permite el origen de staging"
else
  bad "OPTIONS permite el origen de staging"
fi

echo "== Persistencia entre arranques en frio =="
lead_id() {
  curl -s --max-time 60 -X POST \
    -H "Content-Type: application/json" \
    -d '{"service_category":"arquitectura-cloud","contact_name":"Prueba Floci","email":"floci@example.com","company_size":"Mediana empresa","message":"persistencia"}' \
    "${API_BASE}/leads" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin).get("id",""))' 2>/dev/null || true
}

FIRST="$(lead_id)"
SECOND="$(lead_id)"
if [[ "$FIRST" =~ ^[0-9]+$ && "$SECOND" =~ ^[0-9]+$ && "$SECOND" -gt "$FIRST" ]]; then
  ok "POST /leads persiste entre invocaciones (${FIRST} -> ${SECOND})"
else
  bad "POST /leads persiste entre invocaciones (${FIRST:-vacio} -> ${SECOND:-vacio})"
fi

"${AWS[@]}" lambda update-function-code --function-name "$FUNCTION" \
  --s3-bucket "$CODE_BUCKET" --s3-key lambda.zip >/dev/null
for _ in $(seq 1 60); do
  STATE="$("${AWS[@]}" lambda get-function-configuration --function-name "$FUNCTION" \
    --query 'LastUpdateStatus' --output text 2>/dev/null || echo "")"
  [[ "$STATE" == "Successful" || -z "$STATE" ]] && break
  sleep 2
done
THIRD="$(lead_id)"
if [[ "$THIRD" =~ ^[0-9]+$ && "$SECOND" =~ ^[0-9]+$ && "$THIRD" -gt "$SECOND" ]]; then
  ok "POST /leads persiste tras recrear el Lambda (${SECOND} -> ${THIRD})"
else
  bad "POST /leads persiste tras recrear el Lambda (${SECOND:-vacio} -> ${THIRD:-vacio})"
fi
fi

echo
printf 'Resumen: %d PASS, %d FAIL, %d SKIP\n' "$PASS" "$FAIL" "$SKIP"
[[ "$FAIL" -eq 0 ]]
