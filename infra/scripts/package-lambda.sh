#!/usr/bin/env bash
# Empaqueta el backend para AWS Lambda (spec 010-02).
# Uso: ./infra/scripts/package-lambda.sh [ruta-de-salida.zip]
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OUT_ZIP="${1:-${ROOT_DIR}/build/lambda.zip}"
BUILD_DIR="${ROOT_DIR}/build/lambda"
PYTHON_BIN="${PYTHON_BIN:-python3}"
LAMBDA_PLATFORM="${LAMBDA_PLATFORM:-manylinux2014_aarch64}"
LAMBDA_PY_VERSION="${LAMBDA_PY_VERSION:-3.12}"

cd "${ROOT_DIR}"

echo "==> Limpieza"
rm -rf "${BUILD_DIR}"
mkdir -p "${BUILD_DIR}" "$(dirname "${OUT_ZIP}")"

echo "==> Dependencias (requirements-lambda.txt, ${LAMBDA_PLATFORM}, py${LAMBDA_PY_VERSION})"
"${PYTHON_BIN}" -m pip install \
  --quiet \
  --target "${BUILD_DIR}" \
  --implementation cp \
  --python-version "${LAMBDA_PY_VERSION}" \
  --only-binary=:all: \
  --platform "${LAMBDA_PLATFORM}" \
  -r backend/requirements-lambda.txt

echo "==> Codigo de la aplicacion"
cp -r backend "${BUILD_DIR}/backend"
rm -rf \
  "${BUILD_DIR}/backend/tests" \
  "${BUILD_DIR}/backend/__pycache__" \
  "${BUILD_DIR}/backend/.pytest_cache" \
  "${BUILD_DIR}/backend/.mypy_cache" \
  "${BUILD_DIR}/backend/.ruff_cache" \
  "${BUILD_DIR}/backend/Dockerfile" \
  "${BUILD_DIR}/backend/README.md"
rm -f \
  "${BUILD_DIR}"/backend/.env \
  "${BUILD_DIR}"/backend/.env.* \
  "${BUILD_DIR}"/backend/requirements-dev.txt
find "${BUILD_DIR}" -name "__pycache__" -type d -prune -exec rm -rf {} +
find "${BUILD_DIR}" -name "*.pyc" -delete
find "${BUILD_DIR}" -name ".pytest_cache" -type d -prune -exec rm -rf {} +

echo "==> Empaquetado"
rm -f "${OUT_ZIP}"
(cd "${BUILD_DIR}" && zip -qr "${OUT_ZIP}" . -x "*.dist-info/*" "*.pyc")

SIZE_BYTES="$(stat -c%s "${OUT_ZIP}")"
SIZE_MB="$((SIZE_BYTES / 1024 / 1024))"
echo "Artefacto: ${OUT_ZIP} (${SIZE_MB} MB)"

if [[ "${SIZE_BYTES}" -gt 52428800 ]]; then
  echo "ERROR: el zip supera 50 MB; publicar imagen en ECR en su lugar" >&2
  exit 1
fi

echo "Listo."
