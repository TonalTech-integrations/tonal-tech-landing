# 010-02 - Adaptador Lambda (Mangum) y empaquetado

- **Spec padre:** [010 - Despliegue en AWS](../../010-despliegue-aws-s3-lambda.md) (secciones: 5.3, 5.9, 8.3, 6, 7)
- **Estado:** implementada (2026-12-18) — pendiente la verificación en AWS
- **Fecha:** 2026-12-18
- **Tipo:** Backend / Infraestructura
- **Dependencias:** Ninguna (habilita 010-03, 010-04 y 010-05)
- **Suite de pruebas sugerida:** `backend/tests/test_lambda_handler.py`

## 1. Descripción

Ejecuta la aplicación FastAPI existente en AWS Lambda sin reescribir routers, schemas ni servicios. Se añade un adaptador Mangum que traduce eventos de API Gateway a ASGI, se define el empaquetado del artefacto y se saca `init_db()` del arranque por invocación.

## 2. Requisitos cubiertos

| ID padre | Requisito | Prioridad |
|----------|-----------|-----------|
| R5 | Backend en Lambda (Python 3.12, arm64) mediante Mangum, sin cambios de contrato | Alta |
| R10 | `init_db()` no se ejecuta en cada invocación | Alta |
| R16 | `GET /` responde 200 a través del adaptador | Media |

## 3. Diseño

**Adaptador (`backend/lambda_handler.py`).**

```python
from mangum import Mangum

from backend.main import app

handler = Mangum(app, lifespan="auto")
```

`lifespan="auto"` ejecuta el ciclo de vida ASGI en el cold start y lo reutiliza mientras el contenedor siga caliente.

**Arranque (`backend/main.py`).** Hoy:

```python
@app.on_event("startup")
def startup_event() -> None:
    init_db()
```

Pasa a un arranque sin migración: se elimina la llamada a `init_db()` del evento y se crea `backend/scripts/init_db.py` con `python -m backend.scripts.init_db` para ejecutarse como paso único del pipeline o tarea manual. `init_db()` sigue siendo idempotente.

**Dependencias (`backend/requirements-lambda.txt`).** Igual que `backend/requirements.txt` más `mangum>=0.17`, sin `uvicorn` (no se usa en Lambda) y sin `boto3`/`botocore` (los provee el runtime; se fija la versión del runtime en la configuración del Lambda).

**Empaquetado.** Zip con `backend/` y las dependencias instaladas en `--target`; se excluyen `backend/tests`, `.env`, `__pycache__`, `*.pyc`, `.venv` y `docs`. Si el zip supera 50 MB directos o 250 MB descomprimidos, se publica imagen en ECR con el `backend/Dockerfile` adaptado a `CMD ["backend.lambda_handler.handler"]`.

**Configuración del Lambda.** Runtime `python3.12`, arquitectura `arm64`, memoria 1024 MB, timeout 29 s, variables de entorno de 010-04, log group `/aws/lambda/tonal-tech-backend-<ambiente>`.

**Contrato.** Ningún endpoint cambia: `GET /`, `/auth/*`, `/courses/*`, `/lessons/*`, `/payments/*`, `/videos/*`, `/leads/*`, `/admin/*` conservan método, payload y códigos.

**Errores no controlados.** Mangum devuelve `Internal Server Error` en texto plano cuando la aplicación lanza una excepción. Para cumplir el contrato JSON se registra un manejador global en `backend/main.py` que responde `500` con `{"detail": "Internal Server Error"}` y sin traza.

## 4. Especificación funcional (SDD)

- **Entrada:** evento de API Gateway payload 2.0 (`rawPath`, `requestContext.http.method`, `headers`, `body`, `isBase64Encoded`).
- **Salida:** `{statusCode, headers, body, isBase64Encoded}`.
- **Reglas de negocio:**
  - Un único `handler` invocable; Mangum traduce el evento a ASGI.
  - `body` nulo en GET se traduce a cuerpo vacío.
  - `isBase64Encoded=true` se decodifica antes de llegar a FastAPI.
  - Los headers llegan con su nombre original (`Stripe-Signature` incluido).
  - Una excepción no controlada devuelve 500 con cuerpo JSON, sin filtrar trazas al cliente.
- **Casos borde:** cold start con `init_db()` no ejecutado (la app responde y falla con error claro de tabla ausente); path con `trailingSlash`; método no soportado por una ruta (405 desde FastAPI); evento con `multiValueHeaders`.

## 5. Criterios de aceptación

- [x] `backend/lambda_handler.py` expone `handler` y se importa sin efectos secundarios de red.
- [x] `GET /` invocado con un evento payload 2.0 devuelve 200 con `{"status": "ok", "service": "tonal-tech-backend"}`.
- [x] `POST /auth/login` a través del adaptador devuelve el mismo contrato que en local.
- [x] El cuerpo base64 se decodifica correctamente.
- [x] El zip no contiene `backend/tests`, `.env` ni `__pycache__`.
- [x] `init_db()` no se ejecuta durante el manejo de requests.
- [x] El paquete queda dentro del límite de tamaño definido.

Verificado el 2026-12-18 ejecutando el handler desde el zip extraído: `GET /` → 200, `GET /courses` → 200 con 3 cursos, `POST /auth/login` con cuerpo base64 → 401 con `Email o contraseña incorrectos`. El artefacto arm64 pesa 19 MB.

## 6. Casos de prueba (TDD Vanilla)

- `test_lambda_handler_is_callable`: Arrange: importar `backend.lambda_handler`. Act: inspeccionar `handler`. Assert: es invocable.
- `test_lambda_handler_returns_200_for_root_event`: Arrange: evento payload 2.0 `GET /`. Act: invocar. Assert: `statusCode == 200` y cuerpo con `status: ok`.
- `test_lambda_handler_decodes_base64_body`: Arrange: evento con `isBase64Encoded=true`. Act: invocar. Assert: FastAPI recibe el JSON original.
- `test_lambda_handler_maps_path_and_method`: Arrange: evento `POST /auth/login`. Act: invocar. Assert: ruta y método correctos en la aplicación.
- `test_lambda_handler_handles_null_body_on_get`: Arrange: evento `GET /courses` con `body=None`. Act: invocar. Assert: 200, sin excepción.
- `test_lambda_handler_returns_500_json_on_unhandled_error`: Arrange: ruta que lanza excepción (mock). Act: invocar. Assert: `statusCode == 500` y cuerpo JSON sin traza.
- `test_lambda_package_excludes_tests_and_env`: Arrange: construir el zip. Act: listar contenido. Assert: sin `backend/tests`, `.env` ni `__pycache__`.
- `test_lambda_package_size_within_limit`: Arrange: zip construido. Act: medir. Assert: menor al límite configurado.
- `test_startup_does_not_run_init_db_per_invocation`: Arrange: dos invocaciones consecutivas. Act: contar llamadas a `init_db`. Assert: cero.
- `test_init_db_script_is_idempotent`: Arrange: base inicializada. Act: ejecutar `python -m backend.scripts.init_db` dos veces. Assert: sin duplicados ni error.

## 6.1 Artefactos implementados (2026-12-18)

| Archivo | Contenido |
|---------|-----------|
| `backend/lambda_handler.py` | `handler = Mangum(app, lifespan="auto")` |
| `backend/main.py` | Sin `init_db()` en startup; manejador global que responde 500 en JSON |
| `backend/scripts/init_db.py` | `python -m backend.scripts.init_db`, idempotente |
| `backend/requirements-lambda.txt` | Sin `uvicorn` ni `boto3`; añade `mangum>=0.17` |
| `infra/scripts/package-lambda.sh` | Zip con `--platform`/`--python-version` parametrizables y límite de 50 MB |
| `backend/tests/test_lambda_handler.py` | 10 casos TDD del adaptador y del empaquetado |

## 7. Riesgos y consideraciones

- **Cold start:** FastAPI + SQLAlchemy + Stripe + boto3 arrancan en 1–3 s; arm64 y 1024 MB lo reducen. Si se agrava, se evalúa Lambda SnapStart o provisioned concurrency.
- **`lifespan="auto"`:** si el runtime reutiliza el contenedor, el ciclo de vida no se repite; cualquier inicialización debe ser idempotente.
- **Tamaño del paquete:** `psycopg2-binary` y `cryptography` son los mayores; vigilar el límite al añadir dependencias.
- **Dependencia de `mangum`:** fijar versión y revisar compatibilidad con el formato de payload 2.0 en cada actualización.
