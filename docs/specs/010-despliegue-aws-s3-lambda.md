# 010 - Despliegue en AWS: landing en S3 y backend en API Gateway + Lambda

- **Estado:** aprobada (2026-12-18)
- **Fecha:** 2026-12-18
- **Autor:** Equipo Tonal-Tech
- **Specs relacionadas:** 007 (endurecimiento, implementada), 009 (infraestructura en VM, borrador)

## 1. Resumen

La spec 009 define el despliegue del backend en una VM con contenedores y el frontend en GitHub Pages. Esta spec define una **topología serverless en AWS** que sustituye ese destino para el frontend y el backend:

1. **Fase A — landing en S3:** el sitio estático que ya produce `next build` (`output: "export"`, carpeta `out/`) se publica en un bucket S3 privado servido por CloudFront con HTTPS, sin el `basePath` `/tonal-tech-landing` que hoy está fijado en `next.config.mjs`.
2. **Fase B — backend en API Gateway + Lambda:** la aplicación FastAPI existente (`backend/main.py`, 6 routers) se ejecuta en AWS Lambda mediante el adaptador Mangum, expuesta por una HTTP API de API Gateway con ruta `$default`.

El contrato de la API no cambia: los endpoints, payloads y códigos de estado documentados en `docs/ANALISIS-PROYECTO.md` siguen siendo los mismos. Cambia **dónde corre** el código y **cómo se configura**.

Esta spec **reemplaza el requisito R3 de la 009** (frontend en GitHub Pages) y el R4 (backend en contenedor). La 009 sigue vigente para ambientes, secretos, backups, monitoreo y runbooks; cuando la 010 se apruebe, la 009 debe actualizar su §5.1 y §5.2 para reflejar esta topología.

## 2. Objetivos

- Publicar la landing en S3 + CloudFront con HTTPS, rutas limpias y sin `basePath`, lista para un dominio propio.
- Ejecutar el backend FastAPI en Lambda sin reescribir la aplicación, conservando routers, schemas y servicios.
- Exponer la API por API Gateway con una sola ruta proxy que cubra todos los endpoints actuales y futuros.
- Eliminar credenciales estáticas de AWS del backend, usando el rol IAM de ejecución de Lambda.
- Mantener los secretos (Stripe, JWT, base de datos) fuera del repositorio y del paquete de despliegue.
- Adaptar la persistencia PostgreSQL al modelo de conexiones de Lambda sin agotar el servidor de base de datos.
- Automatizar el despliegue con GitHub Actions y OIDC, sin claves AWS de larga vida.
- Definir observabilidad, límites y rollback por componente.

## 3. Alcance

### Incluye
- Cambio de `next.config.mjs` para que `basePath` y `assetPrefix` provengan de `NEXT_PUBLIC_BASE_PATH` (vacío por defecto).
- Bucket S3 privado, política de acceso por Origin Access Control (OAC) y distribución CloudFront con certificado ACM.
- Función de CloudFront para reescribir rutas con `trailingSlash` a `index.html` y respuesta 404 personalizada.
- Estrategia de caché por tipo de archivo (`_next/static` inmutable, HTML revalidado).
- Adaptador Lambda (`backend/lambda_handler.py`) con Mangum y empaquetado del artefacto.
- HTTP API de API Gateway con ruta `$default`, integración proxy y formato de payload 2.0.
- Configuración por variables de entorno y secretos en SSM Parameter Store / Secrets Manager.
- Rol IAM de ejecución con permisos mínimos sobre S3 y logs.
- Ajuste del engine SQLAlchemy para Lambda y ejecución de `init_db()` fuera del cold start.
- Validación de la firma del webhook de Stripe sobre el cuerpo crudo.
- Pipeline de CI/CD con OIDC, invalidación de CloudFront y alias de Lambda.
- Alarmas de CloudWatch, retención de logs y procedimiento de rollback.

### Excluye
- Cambios de funcionalidad de negocio (specs 002–008).
- Migración de datos existentes a RDS (se asume base nueva o dump manual).
- Dominio y DNS definitivos (se documenta el procedimiento, no se contrata).
- Alta disponibilidad multi-región, WAF, Shield Advanced o Kubernetes.
- Sustitución de Stripe o del bucket de videos existente.
- Eliminación de los contenedores (`Dockerfile.frontend`, `backend/Dockerfile`, `podman-compose.yml`), que quedan como entorno local.

## 4. Requisitos

| ID | Requisito | Prioridad |
|----|-----------|-----------|
| R1 | La landing se publica en S3 + CloudFront con HTTPS y sin el prefijo `/tonal-tech-landing` | Alta |
| R2 | `next.config.mjs` toma `basePath`/`assetPrefix` de `NEXT_PUBLIC_BASE_PATH`, con cadena vacía por defecto, y el build sigue siendo `output: "export"` | Alta |
| R3 | El bucket S3 es privado; el acceso público queda bloqueado y solo CloudFront lee mediante OAC | Alta |
| R4 | CloudFront resuelve rutas con `trailingSlash` a `index.html` y devuelve `/404.html` para rutas inexistentes | Alta |
| R5 | El backend corre en Lambda (Python 3.12, arm64) mediante Mangum, sin cambios en el contrato de los endpoints | Alta |
| R6 | API Gateway HTTP API con ruta `$default` e integración proxy cubre todos los métodos y rutas, con payload 2.0 | Alta |
| R7 | CORS se resuelve en una sola capa (FastAPI) y el preflight `OPTIONS` llega al Lambda | Alta |
| R8 | La configuración llega por variables de entorno del Lambda; los secretos viven en SSM/Secrets Manager, nunca en el zip ni en el repositorio | Alta |
| R9 | El Lambda usa el rol IAM de ejecución para S3; no se definen `AWS_ACCESS_KEY_ID` ni `AWS_SECRET_ACCESS_KEY` estáticas | Alta |
| R10 | El engine SQLAlchemy usa `pool_pre_ping`, pool acotado y `init_db()` no se ejecuta en cada invocación | Alta |
| R11 | El webhook de Stripe valida la firma sobre el cuerpo crudo, sin transformación de API Gateway | Alta |
| R12 | El despliegue se automatiza con GitHub Actions y OIDC, sin claves AWS de larga vida | Alta |
| R13 | Existen logs en CloudWatch con retención definida y alarmas de errores, throttles y duración | Media |
| R14 | El rollback por componente está documentado y probado: alias de Lambda y artefacto anterior del frontend | Alta |
| R15 | `PAYMENTS_MOCK=false` es obligatorio en producción y el arranque falla si está activo | Alta |
| R16 | El health check `GET /` responde 200 a través de API Gateway tras cada despliegue | Media |

## 5. Diseño / Arquitectura

### 5.1 Topología

```
USUARIO
   │
   ├── HTTPS ──► CloudFront (ACM, dominio propio)
   │                 │  OAC
   │                 ▼
   │            S3 (bucket privado, out/)
   │                 index.html · 404.html · _next/static/*
   │
   └── fetch JSON (JWT) ──► API Gateway HTTP API ($default)
                                │  AWS_PROXY, payload 2.0
                                ▼
                           Lambda (Python 3.12, arm64, Mangum)
                           backend.main:app
                                │
                 ┌──────────────┼───────────────┬──────────────┐
                 ▼              ▼               ▼              ▼
          PostgreSQL       AWS S3 videos     Stripe API    SSM / Secrets
          (RDS Proxy o     (URLs             (Checkout +   Manager
           pooler)          pre-firmadas)     webhooks)     (config)
```

### 5.2 Frontend: S3 + CloudFront (Fase A)

- **Artefacto:** `out/` generado por `pnpm run build` (`output: "export"`, `trailingSlash: true`, `images.unoptimized: true`).
- **basePath:** hoy `next.config.mjs` fija `'/tonal-tech-landing'`; pasa a `process.env.NEXT_PUBLIC_BASE_PATH ?? ''`. Los componentes ya leen `process.env.NEXT_PUBLIC_BASE_PATH` (`components/site-header.tsx`, `components/academy-section.tsx`, `components/course-detail.tsx`, `components/academy/*`), por lo que con cadena vacía las rutas de imágenes quedan en la raíz.
- **Bucket:** nombre por ambiente (`tonal-tech-landing-prod`), bloqueo de acceso público activado, versionado activado para rollback.
- **CloudFront:** origen S3 con OAC, `DefaultRootObject=index.html`, certificado ACM en `us-east-1`, `AlternateDomainNames` con el dominio propio, HTTP redirigido a HTTPS, compresión activada.
- **Reescritura de rutas:** CloudFront Function en `viewer-request` que convierte `/academy/` en `/academy/index.html` y `/` en `/index.html`; sin ella, el origen S3 REST no resuelve index documents por prefijo.
- **Errores:** respuesta personalizada 403 y 404 hacia `/404.html` con código 404.
- **Caché:** `_next/static/*` con `public, max-age=31536000, immutable`; `*.html` y `*.txt` con `public, max-age=0, must-revalidate`.
- **Invalidación:** `/*` tras cada despliegue.

### 5.3 Backend: Lambda + Mangum (Fase B)

- **Adaptador:** `backend/lambda_handler.py` expone `handler = Mangum(app, lifespan="auto")`, importando `app` desde `backend.main`.
- **Empaquetado:** zip con `backend/` y dependencias de `backend/requirements-lambda.txt`; se excluyen `backend/tests`, `.env`, `__pycache__` y `boto3`/`botocore` (los provee el runtime). Alternativa aceptada: imagen de contenedor en ECR si el zip supera el límite.
- **Runtime:** Python 3.12, arquitectura arm64, memoria 1024 MB, timeout 29 s (por debajo del máximo de 30 s de API Gateway).
- **Arranque:** `init_db()` deja de ejecutarse en `@app.on_event("startup")` en cada cold start; pasa a un paso de migración (`python -m backend.scripts.init_db`) ejecutado en el pipeline o manualmente. El startup conserva solo verificaciones baratas.
- **Estado:** el proceso es efímero; no se guarda estado en memoria entre invocaciones (el token JWT es stateless y la sesión de BD se abre por request).

### 5.4 API Gateway

- **Tipo:** HTTP API (más barata y simple que REST API para proxy Lambda).
- **Ruta:** `$default` con `AWS_PROXY`, que cubre `/`, `/auth/*`, `/courses/*`, `/lessons/*`, `/payments/*`, `/videos/*`, `/leads/*`, `/admin/*` sin declarar cada ruta.
- **Payload:** formato 2.0; Mangum traduce `requestContext.http.method`, `rawPath` y `headers` al objeto ASGI.
- **CORS:** desactivado en API Gateway para no duplicar cabeceras; lo emite `CORSMiddleware` de FastAPI con `CORS_ORIGINS`.
- **Stage:** `$default` con auto-deploy; throttling por defecto y límite de integración de 29 s.
- **Dominio:** `api.<dominio>` con certificado ACM y registro DNS alias.

### 5.5 Configuración y secretos

Variables de entorno del Lambda (solo nombres, ninguna con valor secreto):

`ENVIRONMENT`, `AWS_S3_BUCKET`, `CORS_ORIGINS`, `APP_URL`, `PAYMENTS_MOCK`, `JWT_ALGORITHM`, `ACCESS_TOKEN_EXPIRE_MINUTES`.

- `AWS_REGION` no se declara: es una variable reservada por Lambda y la establece el runtime.
- Los 5 secretos **no se inyectan en el despliegue**. `backend/config.py` los lee en runtime desde SSM Parameter Store como `SecureString`, con una sola llamada `ssm:GetParameters` (`WithDecryption=True`) por ambiente en el arranque frío:

  | Parámetro | Campo de `Settings` |
  |-----------|---------------------|
  | `/tonal-tech/<ambiente>/stripe/secret-key` | `stripe_secret_key` |
  | `/tonal-tech/<ambiente>/stripe/webhook-secret` | `stripe_webhook_secret` |
  | `/tonal-tech/<ambiente>/stripe/price-id` | `stripe_price_id` |
  | `/tonal-tech/<ambiente>/jwt/secret-key` | `jwt_secret_key` |
  | `/tonal-tech/<ambiente>/database/url` | `database_url` |

- El mapeo es por `Name`, no por orden de respuesta; cada parámetro debe existir, ser `SecureString` y no estar vacío. Cualquier desviación aborta el arranque sin caer en variables de entorno alternativas y sin exponer valores ni mensajes del SDK.
- La lectura solo ocurre en Lambda (`AWS_LAMBDA_FUNCTION_NAME` presente) y exige `ENVIRONMENT` en `staging` o `prod`. En dev se sigue usando `.env`.
- **Rotación:** el valor nuevo se toma en el siguiente arranque frío; no hace falta redesplegar ni reiniciar el stack, basta con actualizar el parámetro.
- `AWS_ACCESS_KEY_ID` y `AWS_SECRET_ACCESS_KEY` **no se definen**: `boto3` usa la cadena de credenciales por defecto y toma el rol del Lambda.
- `backend/config.py` acepta ambas claves como opcionales y `backend/services/storage.py` solo las pasa al cliente cuando existen.
- `PAYMENTS_MOCK=false` obligatorio en producción (coherente con 009 §8.1).

### 5.6 Base de datos

- **Producción:** PostgreSQL gestionado (RDS o Aurora Serverless v2) con **RDS Proxy**, o un pooler externo (Neon/Supabase) mientras el volumen sea bajo.
- **Engine:** `create_engine(DATABASE_URL, pool_pre_ping=True, pool_size=1, max_overflow=0, pool_recycle=300, connect_args={"connect_timeout": 5})` cuando corre en Lambda.
- **Migraciones:** `init_db()` se ejecuta como tarea única, no en cada invocación; sigue siendo idempotente (ya lo es: crea tablas si faltan y siembra cursos solo si no existen).
- **Límite:** sin RDS Proxy o pooler, N invocaciones concurrentes abren N conexiones y agotan `max_connections`.

### 5.7 Webhook de Stripe

- `POST /payments/webhook` lee `await request.body()` y valida con `Stripe-Signature`; el cuerpo debe llegar **byte a byte**.
- API Gateway no debe transformar el body; Mangum decodifica `isBase64Encoded` cuando aplica.
- El evento se registra por `event_id` para idempotencia (ya implementado en 007-h).

### 5.8 CI/CD

- **Autenticación:** GitHub Actions con `permissions: id-token: write` y `aws-actions/configure-aws-credentials` asumiendo un rol por ambiente. Sin `AWS_ACCESS_KEY_ID` en secrets.
- **Jobs:** `backend-tests` → `frontend-checks` → `build-frontend` → `deploy-frontend` (S3 sync + invalidación) → `package-lambda` → `deploy-lambda` (`update-function-code`, `publish-version`, `update-alias`) → `smoke`.
- **Producción:** environment con revisores obligatorios (aprobación manual), coherente con 009 §5.7.

### 5.9 Matriz de ambientes

| Aspecto | dev | staging | prod |
|---------|-----|---------|------|
| Frontend | `pnpm dev` (3000) | Bucket + distribución staging | Bucket + distribución prod, dominio propio |
| Backend | `uvicorn --reload` (8000) | Lambda + HTTP API staging | Lambda + HTTP API prod, alias `live` |
| Base de datos | SQLite / Postgres local | PostgreSQL staging | PostgreSQL prod con RDS Proxy |
| Stripe | `PAYMENTS_MOCK=true` | Claves `test` | Claves `live` |
| Credenciales AWS | Perfil local | Rol OIDC staging | Rol OIDC prod con aprobación |
| `CORS_ORIGINS` | `http://localhost:3000` | Dominio staging | Dominio prod |

### 5.10 Sub-specs y orden de ejecución

| Sub-spec | Tema | Fase | Depende de |
|----------|------|------|------------|
| 010-01 | Frontend estático en S3 + CloudFront | A | — |
| 010-02 | Adaptador Lambda (Mangum) y empaquetado | B | — |
| 010-03 | API Gateway HTTP API y ruteo | B | 010-02 |
| 010-04 | Configuración, secretos y rol IAM | B | 010-02 |
| 010-05 | Base de datos para Lambda | B | 010-02 |
| 010-06 | CI/CD con OIDC | A y B | 010-01, 010-03 |
| 010-07 | Observabilidad, límites y rollback | B | 010-03, 010-06 |

Orden recomendado: **010-01 primero** (deja la landing publicada y verificable), después 010-02 → 010-03 → 010-04 → 010-05, y al final 010-06 → 010-07.

## 6. Criterios de aceptación

- [ ] `pnpm run build` genera `out/index.html` y `out/404.html` sin prefijo de ruta en los assets.
- [ ] La landing responde 200 por HTTPS en el dominio de CloudFront y las rutas `/academy/` y `/success/` cargan su `index.html`.
- [ ] Una ruta inexistente devuelve la página `404.html` con código 404.
- [ ] El bucket S3 rechaza el acceso público directo y solo CloudFront puede leerlo.
- [ ] `GET /` a través de API Gateway devuelve `{"status": "ok", "service": "tonal-tech-backend"}` con 200.
- [ ] `POST /auth/register`, `POST /auth/login`, `GET /courses` y `GET /lessons/{id}/stream-url` funcionan a través de API Gateway con el mismo contrato actual.
- [ ] El preflight `OPTIONS` desde el dominio del frontend devuelve las cabeceras CORS correctas.
- [ ] El Lambda no tiene `AWS_ACCESS_KEY_ID` ni `AWS_SECRET_ACCESS_KEY` en su configuración y aun así genera URLs pre-firmadas.
- [ ] Ningún secreto aparece en el zip del Lambda, en el repositorio ni en los logs del pipeline.
- [ ] El webhook de Stripe acepta un evento firmado y rechaza uno con firma inválida a través de API Gateway.
- [ ] `init_db()` no se ejecuta en cada invocación y la base conserva sus datos entre cold starts.
- [ ] El pipeline despliega sin claves AWS estáticas y el job de producción exige aprobación manual.
- [ ] Existe una alarma de CloudWatch para errores del Lambda y los logs tienen retención definida.
- [ ] El rollback del Lambda a la versión anterior y el del frontend al artefacto anterior están probados.

## 7. Riesgos y consideraciones

- **Cold start:** el arranque de FastAPI + SQLAlchemy + boto3 puede tardar 1–3 s. Mitigación: arm64, 1024 MB, menos dependencias en el zip y `init_db()` fuera del arranque.
- **Conexiones a base de datos:** sin RDS Proxy o pooler, la concurrencia de Lambda agota PostgreSQL. Es el riesgo más alto de esta spec.
- **Límite de 30 s de API Gateway:** cualquier operación síncrona (Stripe, S3) debe caber en 29 s; las tareas largas van a procesos asíncronos.
- **Tamaño del paquete:** `psycopg2-binary`, `SQLAlchemy`, `stripe` y `python-jose` suman; si el zip supera el límite de 50 MB directos, se usa imagen en ECR.
- **`output: "export"`:** el frontend no lee variables en runtime; cambiar `NEXT_PUBLIC_API_BASE_URL` exige rebuild y redeploy.
- **Conflicto con la 009:** la 009 describe GitHub Pages y contenedores; al aprobar la 010 hay que actualizar su §5.1 y §5.2 para no dejar dos verdades.
- **Costo:** S3 y CloudFront son marginales; Lambda y API Gateway son por uso; **RDS es el costo dominante** y debe presupuestarse aparte.
- **Secretos en historial:** si algún `.env` se comiteó alguna vez, hay que rotar esos valores aunque el archivo ya no esté.
- **CORS:** `CORS_ORIGINS` en producción debe listar solo el dominio del frontend; un `*` invalida la protección.

## 8. Especificación funcional (SDD)

### 8.1 Build del frontend

- **Entrada:** `NEXT_PUBLIC_BASE_PATH` (vacío o `/prefijo`) y `NEXT_PUBLIC_API_BASE_URL`.
- **Salida:** carpeta `out/` con `index.html`, `404.html`, `academy/index.html`, `success/index.html` y `_next/static/*`.
- **Reglas:** con `NEXT_PUBLIC_BASE_PATH` vacío, ningún asset ni enlace contiene `/tonal-tech-landing`; `trailingSlash` se mantiene en `true`; las imágenes siguen sin optimización.
- **Casos borde:** variable ausente (se asume vacío); valor con `/` final (se normaliza sin barra final); build sin `NEXT_PUBLIC_API_BASE_URL` (cae a `http://localhost:8000`, aceptable solo en dev).

### 8.2 Publicación en S3 y CloudFront

- **Entrada:** `out/` + nombre de bucket + ID de distribución.
- **Salida:** objetos sincronizados, caché invalidada, sitio servido por HTTPS.
- **Reglas:** `aws s3 sync out/ s3://<bucket> --delete`; `_next/static/*` con caché inmutable; HTML con caché corta; invalidación `/*` al finalizar; fallo de sincronización detiene el despliegue.
- **Casos borde:** objeto eliminado del build (se borra del bucket por `--delete`); invalidación con más de 1000 rutas (se usa `/*`); distribución aún desplegando (se espera `InProgress=false`).

### 8.3 Invocación del Lambda

- **Entrada:** evento de API Gateway payload 2.0 (`rawPath`, `requestContext.http.method`, `headers`, `body`, `isBase64Encoded`).
- **Salida:** `{statusCode, headers, body, isBase64Encoded}`.
- **Reglas:** el handler es único (`handler`); el evento se traduce a ASGI; los errores no controlados devuelven 500 con cuerpo JSON; el cuerpo base64 se decodifica antes de llegar a FastAPI.
- **Casos borde:** `body` nulo en GET; `isBase64Encoded=true`; header `Stripe-Signature` presente; path con `trailingSlash`.

### 8.4 Ruteo en API Gateway

- **Entrada:** cualquier método y ruta.
- **Salida:** invocación del Lambda con el path original.
- **Reglas:** `$default` cubre todo; no se declaran rutas individuales; CORS del gateway desactivado; timeout de integración 29 s.
- **Casos borde:** `OPTIONS` de preflight; ruta con varios segmentos (`/admin/leads/12`); método no usado (`DELETE /courses`) que debe llegar al Lambda y responder 405 desde FastAPI.

### 8.5 Configuración y secretos

- **Entrada:** variables de entorno del Lambda + una lectura `ssm:GetParameters` de los 5 `SecureString` del ambiente.
- **Salida:** `Settings` válidas al primer uso, con una sola llamada a SSM por ambiente y arranque frío.
- **Reglas:** claves AWS estáticas opcionales; `PAYMENTS_MOCK=false` en prod; `JWT_SECRET_KEY` obligatoria; error de arranque nombra la variable o el parámetro faltante; sin valores ni errores del SDK en el mensaje; sin inyección de secretos en el despliegue.
- **Casos borde:** variable ausente; valor vacío; parámetro ausente, vacío o que no sea `SecureString`; respuesta de SSM en orden distinto al solicitado; secreto rotado sin redeploy (se lee en cada cold start).

### 8.6 Base de datos

- **Entrada:** `DATABASE_URL` del secreto.
- **Salida:** sesión por request, cerrada al finalizar.
- **Reglas:** `pool_pre_ping=True`, `pool_size=1`, `max_overflow=0`, `pool_recycle=300`; `init_db()` fuera del arranque; SQLite prohibido en prod.
- **Casos borde:** base inaccesible (error claro, sin reintento infinito); timeout de conexión 5 s; cold start concurrente.

### 8.7 Webhook

- **Entrada:** cuerpo crudo + `Stripe-Signature`.
- **Salida:** 200 con `{"received": true, "type": ...}` o 400 con detalle.
- **Reglas:** firma validada sobre bytes exactos; sin firma → 400; firma inválida → 400; evento repetido no duplica efectos.
- **Casos borde:** cuerpo base64; header en minúsculas; evento no manejado (no-op).

### 8.8 Despliegue y rollback

- **Entrada:** commit en `main` + aprobación (prod).
- **Salida:** frontend y backend en la versión del commit, smoke test en verde.
- **Reglas:** el despliegue falla si los tests fallan; el alias `live` apunta a la versión publicada; el rollback mueve el alias a la versión anterior y re-sincroniza el artefacto previo del frontend.
- **Casos borde:** smoke test falla tras deploy (rollback inmediato); versión anterior eliminada (se republica desde el sha).

## 9. Casos de prueba (TDD Vanilla)

- `test_next_config_uses_env_base_path`: Arrange: `NEXT_PUBLIC_BASE_PATH` sin definir. Act: cargar `next.config.mjs`. Assert: `basePath === ''` y `assetPrefix === ''`.
- `test_next_config_accepts_custom_base_path`: Arrange: `NEXT_PUBLIC_BASE_PATH=/prefijo`. Act: cargar la configuración. Assert: `basePath === '/prefijo'`.
- `test_static_export_contains_index_and_404`: Arrange: ejecutar `pnpm run build`. Act: listar `out/`. Assert: existen `index.html` y `404.html`.
- `test_static_export_has_no_legacy_base_path`: Arrange: build con basePath vacío. Act: grep `/tonal-tech-landing` en `out/`. Assert: cero coincidencias.
- `test_static_export_points_to_configured_api_url`: Arrange: `NEXT_PUBLIC_API_BASE_URL=https://api.example.com`. Act: inspeccionar el bundle. Assert: la URL aparece y no hay `localhost:8000`.
- `test_cloudfront_function_rewrites_trailing_slash`: Arrange: URI `/academy/`. Act: ejecutar la función. Assert: devuelve `/academy/index.html`.
- `test_cloudfront_function_keeps_asset_paths`: Arrange: URI `/_next/static/chunk.js`. Act: ejecutar la función. Assert: devuelve la misma URI sin cambios.
- `test_s3_sync_sets_immutable_cache_for_static_assets`: Arrange: despliegue del frontend. Act: leer `Cache-Control` de un objeto en `_next/static/`. Assert: contiene `immutable` y `max-age=31536000`.
- `test_s3_bucket_blocks_public_access`: Arrange: bucket configurado. Act: consultar su configuración. Assert: las cuatro opciones de bloqueo público están activas.
- `test_lambda_handler_is_callable`: Arrange: importar `backend.lambda_handler`. Act: inspeccionar `handler`. Assert: es invocable.
- `test_lambda_handler_returns_200_for_root_event`: Arrange: evento payload 2.0 con `GET /`. Act: invocar el handler. Assert: `statusCode == 200` y cuerpo con `status: ok`.
- `test_lambda_handler_decodes_base64_body`: Arrange: evento con `isBase64Encoded=true` y body codificado. Act: invocar. Assert: FastAPI recibe el JSON original.
- `test_lambda_handler_maps_path_and_method`: Arrange: evento `POST /auth/login`. Act: invocar. Assert: la ruta y el método llegan correctos a la aplicación.
- `test_lambda_package_excludes_tests_and_env`: Arrange: construir el zip. Act: listar su contenido. Assert: no contiene `backend/tests`, `.env` ni `__pycache__`.
- `test_lambda_package_size_within_limit`: Arrange: zip construido. Act: medir tamaño. Assert: menor al límite configurado (50 MB directo o 250 MB descomprimido).
- `test_startup_does_not_run_init_db_per_invocation`: Arrange: dos invocaciones consecutivas. Act: contar llamadas a `init_db`. Assert: cero durante el manejo de requests.
- `test_settings_allow_absent_static_aws_keys`: Arrange: entorno sin `AWS_ACCESS_KEY_ID` ni `AWS_SECRET_ACCESS_KEY`. Act: instanciar `Settings`. Assert: no lanza error y ambos campos son `None`.
- `test_storage_uses_default_credential_chain_when_keys_absent`: Arrange: settings sin claves estáticas. Act: construir el cliente S3. Assert: no se pasan credenciales explícitas.
- `test_prod_rejects_payments_mock_true`: Arrange: ambiente prod con `PAYMENTS_MOCK=true`. Act: validar arranque. Assert: error explícito.
- `test_missing_required_env_var_names_it_in_error`: Arrange: entorno sin `AWS_S3_BUCKET`. Act: instanciar `Settings`. Assert: el mensaje menciona `AWS_S3_BUCKET`.
- `test_engine_uses_pool_pre_ping_and_small_pool`: Arrange: configuración de Lambda. Act: crear el engine. Assert: `pool_pre_ping=True`, `pool_size=1`, `max_overflow=0`.
- `test_init_db_is_idempotent`: Arrange: base ya inicializada. Act: ejecutar `init_db()` dos veces. Assert: no duplica cursos ni tablas.
- `test_webhook_signature_uses_raw_body`: Arrange: cuerpo con espacios y orden exacto + firma válida. Act: `POST /payments/webhook`. Assert: 200; con el cuerpo reserializado, 400.
- `test_webhook_rejects_missing_signature_header`: Arrange: request sin `Stripe-Signature`. Act: `POST /payments/webhook`. Assert: 400.
- `test_preflight_options_returns_cors_headers`: Arrange: `OPTIONS /courses` con `Origin` del frontend. Act: invocar por API Gateway. Assert: cabeceras `Access-Control-Allow-Origin` y métodos permitidos.
- `test_default_route_catches_nested_path`: Arrange: `GET /admin/leads/12`. Act: invocar por API Gateway. Assert: llega al Lambda con el path completo.
- `test_workflow_uses_oidc_not_static_keys`: Arrange: workflow de despliegue. Act: inspeccionar credenciales. Assert: usa `role-to-assume` y no hay `AWS_ACCESS_KEY_ID`.
- `test_deploy_requires_tests_to_pass`: Arrange: job de despliegue. Act: inspeccionar dependencias. Assert: depende de `backend-tests` y `frontend-checks`.
- `test_prod_deploy_requires_manual_approval`: Arrange: job de producción. Act: inspeccionar configuración. Assert: environment con revisores y sin disparo automático.
- `test_frontend_deploy_invalidates_cloudfront`: Arrange: job de frontend. Act: inspeccionar pasos. Assert: ejecuta invalidación `/*` tras el `s3 sync`.
- `test_lambda_deploy_updates_alias`: Arrange: job de backend. Act: inspeccionar pasos. Assert: publica versión y actualiza el alias `live`.
- `test_alarm_exists_for_lambda_errors`: Arrange: stack desplegado. Act: consultar alarmas. Assert: existe alarma sobre `Errors` con acción SNS.
- `test_log_group_has_retention`: Arrange: log group del Lambda. Act: consultar retención. Assert: valor definido y distinto de "nunca expira".
- `test_rollback_alias_points_to_previous_version`: Arrange: versión N desplegada con fallo. Act: ejecutar rollback. Assert: el alias apunta a N-1 y el health check responde 200.
- `test_smoke_test_hits_health_endpoint`: Arrange: despliegue completado. Act: ejecutar smoke. Assert: `GET /` devuelve 200 en menos de 60 s.

## 10. Sub-specs

| Sub-spec | Tema | Estado |
|----------|------|--------|
| [010-01](specs_funcionalidad/010-despliegue-aws/010-01-frontend-s3-cloudfront.md) | Frontend estático en S3 + CloudFront | implementada (2026-12-18), pendiente verificación en AWS |
| [010-02](specs_funcionalidad/010-despliegue-aws/010-02-lambda-mangum.md) | Adaptador Lambda (Mangum) y empaquetado | implementada (2026-12-18), pendiente verificación en AWS |
| [010-03](specs_funcionalidad/010-despliegue-aws/010-03-api-gateway.md) | API Gateway HTTP API y ruteo | implementada (2026-12-18), pendiente verificación en AWS |
| [010-04](specs_funcionalidad/010-despliegue-aws/010-04-configuracion-secretos-iam.md) | Configuración, secretos y rol IAM | implementada (2026-12-18), pendiente verificación en AWS |
| [010-05](specs_funcionalidad/010-despliegue-aws/010-05-base-datos-lambda.md) | Base de datos para Lambda | implementada (2026-12-18), pendiente verificación en AWS |
| [010-06](specs_funcionalidad/010-despliegue-aws/010-06-ci-cd-oidc.md) | CI/CD con OIDC | implementada (2026-12-18), pendiente verificación en AWS |
| [010-07](specs_funcionalidad/010-despliegue-aws/010-07-observabilidad-rollback.md) | Observabilidad, límites y rollback | implementada (2026-12-18), pendiente verificación en AWS |
