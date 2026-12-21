# Handoff — tonal-tech-landing

- **Fecha del handoff:** 2026-12-21 (creado 2026-09-24)
- **Propósito:** Retomar el trabajo en otra sesión sin perder contexto.
- **Autor del proyecto:** Erick Marin

## 0. ATENCIÓN — Estado actual (leer primero)

**Fase del ciclo:** **spec 010 completa en código** (despliegue AWS: landing en S3 + CloudFront, backend en API Gateway + Lambda). Las 7 sub-specs 010-01 a 010-07 están implementadas y verificadas en local con **177/177 tests backend** y **15/15 frontend**. **Nada se ha desplegado en AWS**: faltan crear los 5 stacks de CloudFormation y verificar los criterios de infraestructura. Metodología SDD + TDD Vanilla.

**Restricción de sesión vigente (fijada por el usuario el 2026-09-24):** solo se puede **editar** archivos dentro de `/home/danh/Documentos/PROYECTOS/LandingPage`. Se pueden **leer** archivos de otros proyectos pero nunca editarlos.

Qué se hizo (2026-09-24 a 2026-09-29):

1. Análisis (`docs/ANALISIS-PROYECTO.md`, 14 riesgos) y 9 specs revisadas contra el código.
2. Sub-specs de `docs/specs/specs_funcionalidad/` (002, 003, 004) afinadas y decisiones confirmadas propagadas a los padres. Sin credenciales los endpoints responden **401** (FastAPI>=0.122); 403 solo para no-admin o sin inscripción.
3. **Spec 007 implementada (ítems a–k):**
   - Backend: `backend/tests/` con 38 tests (pytest, SQLite temporal; `backend/requirements-dev.txt`); `CourseId` enum eliminado (`course_id: str` validado contra la tabla `courses`, `stripe_price_id` por curso); JWT obligatorio en `checkout-session` y `download-url` (deprecado), admin en `upload-url`; `JWT_SECRET_KEY` sin default; webhook con `charge.refunded`, `async_payment_failed` e idempotencia por `event_id`; `stream-url` devuelve `expires_at`.
   - Contenedores: `backend/Dockerfile` (sin `.env` falso, sin `--reload`, 2 workers, no-root, healthcheck); `Dockerfile.frontend` multi-stage con nginx (`nginx.conf`, basePath `/tonal-tech-landing`); imágenes construidas y probadas con docker.
   - Frontend: `lib/products.ts` eliminado (landing consume el backend); ESLint 9 añadido (`eslint.config.mjs`, 0 errores/0 avisos); `ignoreBuildErrors` eliminado; `VideoPlayer` refresca la URL pre-firmada.
   - CI: `.github/workflows/deploy.yml` con jobs `backend-tests`, `frontend-checks`, `backend-image`; deploy depende de los tres (no ejecutado aún en GitHub).
   - Migración PostgreSQL verificada contra `postgres:16` real. `SQLAlchemy<2.1` fijado (2.1 usa psycopg v3).
4. **007 cerrada (2026-10-01):** tests de frontend con vitest 3 + vite 6 (fijados por el Node 18 local; vitest 4/vite 7 exigen Node 20+) + testing-library. `vitest.config.ts`, `vitest.setup.ts`, script `pnpm test`; `video-player.test.tsx` (6 casos de §9(j)), `academy-section.test.tsx` (2, incluido `test_landing_academy_section_uses_backend_catalog` de 007(d)) y `course-detail.test.tsx` (3). **11/11 tests pasan**; lint y typecheck en 0. El job `frontend-checks` del CI ahora ejecuta `pnpm test` (aún sin correr en GitHub).
5. **002 y 003 aprobadas (2026-10-01)** con 4 decisiones registradas en 002 §5.3/§7: `quote_params` se crea con el lead (`version=1`); tests de frontend colocados (`components/*.test.tsx`, no `__tests__/`); tras 003 la tarjeta Labs navega a `/labs` y deja de abrir el panel; orden: 002 completa antes que 003.
6. **002-01 implementada (2026-10-01):** `POST /leads` público (`backend/routers/leads.py`); modelos `Lead` y `QuoteParams` en `persistence.py` (`status` como String, no enum nativo — lección de `purchasestatus`); schemas `LeadCreate`/`LeadCreatedResponse` en `backend/schemas.py` (`SERVICE_CATEGORIES`, `COMPANY_SIZES`); respuesta sin `message` ni `assigned_agent_id`. 12 tests en `backend/tests/test_leads_crear_lead_publico.py`. Para correr pytest en esta máquina se creó `.venv/` en la raíz (python3.12; añadido a `.gitignore`): `.venv/bin/python -m pytest backend/tests -q`.
7. **002-02 implementada (2026-10-01):** `GET /admin/leads` con filtros combinables (`status`, `service_category`, rango `from`/`to` por `created_at`), paginación (`page`/`page_size`, máx. 100 → 422) y orden `created_at desc`. `list_leads()` en `persistence.py` (con `func.count` para `total`), `admin_router` (prefijo `/admin`) en `backend/routers/leads.py` reutilizando `require_admin` del router admin. 10 tests en `backend/tests/test_leads_listar_admin.py` (incluye caso borde `page` fuera de rango → lista vacía). **60/60 backend pasan**.
8. **Spec 010 implementada completa (2026-12-18):** 7 sub-specs, 5 commits, 177/177 tests backend. Detalle en §6.4. Nada desplegado en AWS.

## 1. ¿Qué es el proyecto?

Landing page + plataforma B2B de **Tonal-Tech** (empresa de tecnología). Es la entrada principal de clientes: cotización de 4 líneas de servicio (Optimización Comercial y Analítica, Arquitectura Cloud, Ciberseguridad y Cumplimiento, Soporte de Cómputo), escaparate de apps propias (Labs) y plataforma de cursos tipo Udemy (Academy, gratuitos y de pago con Stripe), más un dashboard oculto de administración. La cotización arranca **manual** y migra a **IA** por fases.

## 2. Ubicación y entorno

- **Ruta base:** `/home/danh/Documentos/PROYECTOS/LandingPage`
- **Entorno:** Linux (CachyOS), bash. **Sí es repositorio git**; rama de trabajo `develop`, remoto `origin` = `TonalTech-integrations/tonal-tech-landing`.
- **Stack:** Next.js 16.3 + React 19 + TS estricto (frontend, **export estático** a GitHub Pages) · FastAPI + SQLAlchemy + Pydantic v2 (backend) · PostgreSQL prod / SQLite dev · Stripe Checkout + webhooks · AWS S3 (URLs pre-firmadas) · Docker/Podman.

### Estructura relevante

```
tonal-tech-landing/
├── docs/
│   ├── FUNCIONALIDAD.md          ← visión del usuario (insumo, no es spec)
│   ├── ANALISIS-PROYECTO.md      ← análisis SDD+TDD del estado actual (14 deudas)
│   ├── HANDOFF.md                ← este documento
│   ├── COMPACT.md                ← versión ultra-resumida para restaurar contexto
│   └── specs/
│       ├── 001-analisis-gaps.md              ← matriz visión-vs-realidad + roadmap 4 fases
│       ├── 002-cotizacion-b2b.md             ← leads/cotización manual (REVISADA ✓)
│       ├── 003-tonal-labs.md                 ← sección Labs (REVISADA ✓)
│       ├── 004-academy-cursos-gratuitos.md   ← cursos gratuitos (REVISADA ✓)
│       ├── 005-dashboard-admin.md            ← dashboard /admin (REVISADA ✓)
│       ├── 006-metricas-acceso.md            ← tracking de visitas (REVISADA ✓)
│       ├── 007-endurecimiento-seguridad.md   ← deuda técnica/seguridad (REVISADA ✓)
│       ├── 008-ia-cotizacion.md              ← Fase 4: cotización por IA (REVISADA ✓)
│       ├── 009-infraestructura-despliegue-operacion.md ← ambientes, deploy, ops (REVISADA ✓)
│       ├── 010-despliegue-aws-s3-lambda.md   ← landing en S3 + backend en API Gateway/Lambda (REVISADA ✓)
│       └── README.md                         ← guía de uso de specs (SDD + TDD Vanilla)
├── app/         (Next.js: page.tsx landing, academy/, success/; NO hay /admin ni /labs)
├── components/  (lead-panel.tsx, service-grid.tsx, site-header.tsx, academy/*, ...)
├── backend/     (FastAPI: main.py, config.py, schemas.py, lambda_handler.py, routers/{auth,courses,payments,videos,admin,leads}.py,
│                 services/{persistence,stripe,storage}.py, scripts/init_db.py — 5 tablas + enrollments/purchases/progress)
├── lib/         (api.ts cliente HTTP+JWT, tonal-data.ts; products.ts eliminado en 007(d))
├── infra/       (despliegue AWS: cloudformation/{frontend,backend,api,oidc,observability}.yaml,
│                 cloudfront/rewrite-index.js, scripts/{deploy-frontend,deploy-api,seed-parameters,package-lambda,rollback-lambda,rollback-frontend}.sh)
├── Dockerfile.frontend / backend/Dockerfile / podman-compose.yml  (endurecidos en 007(f): nginx sirve out/, uvicorn sin --reload, no-root)
└── .github/workflows/
    ├── deploy.yml      (GitHub Pages: backend-tests, frontend-checks [lint+typecheck+test], backend-image; respaldo)
    └── deploy-aws.yml  (AWS con OIDC: 7 jobs hasta smoke con rollback del alias)
```

## 3. Decisiones ya tomadas

- **Metodología:** SDD (spec antes que código) + TDD Vanilla (tests AAA, sin frameworks BDD). Ciclo iterativo: Planificación → Requerimientos → Diseño → Codificación → Pruebas → Deploy → Mantenimiento.
- **Formato de specs:** el TEMPLATE del proyecto GPI (Resumen / Objetivos / Alcance / Requisitos / Diseño / Criterios de aceptación / Riesgos) + secciones "Especificación funcional (SDD)" y "Casos de prueba (TDD Vanilla)".
- **Roadmap en 4 fases** (spec 001): F1 fundamentos (007) → F2 cotización manual + Labs + cursos gratuitos (002, 003, 004) → F3 dashboard + métricas (005, 006) → F4 IA de cotización (008). **009 es transversal** (ambientes/deploy/operación).
- **La migración manual→IA está diseñada desacoplada:** interfaz `QuoteService` con `ManualQuoteService` (F2) e `AIQuoteService` (F4), selección por `QUOTE_SERVICE=manual|ai` (spec 002 §5.2 / 008 §5.1).
- **Leads aceptan 6 categorías** (4 cotizables + `labs`/`academy` como consulta general — corrección del 2026-09-24, porque el formulario real ofrece las 6).
- **Backend para datos de Labs** (no estáticos), justificado en spec 003 §5.
- **Numeración:** 008 = IA de cotización (ya ocupado); infraestructura quedó en **009** (el usuario tenía un borrador sin guardar llamado `008-infraestructura-...`).

## 4. Hallazgos críticos de la revisión (2026-09-24) — no perderlos

1. **Enum `CourseId` bloquea vender cursos nuevos (CRÍTICO):** `CheckoutSessionRequest.course_id` es un enum de 3 valores fijos (`backend/schemas.py`), `Purchase.course_id` es `SqlEnum(CourseId)` en BD y `COURSE_VIDEO_KEYS` está hardcodeado en `services/stripe.py`. **Ningún curso creado por el admin puede comprarse hoy** (422 por enum). Corrección asignada a spec **007(d)**: `course_id: str` validado contra BD, migrar `Purchase.course_id` a `String`, eliminar `COURSE_VIDEO_KEYS`.
2. **Bug de preset en el panel de leads:** `ServiceGrid` llama `openLead(service.title)` pero 2 de 4 títulos no coinciden con `serviceCategoriesForm` (p. ej. "Ciberseguridad Avanzada y Cumplimiento" ≠ "Ciberseguridad Avanzada") → el pill preseleccionado no se activa. Spec **002** manda mapear por `id` de servicio.
3. **Códigos de auth (recurrente en las specs):** `HTTPBearer` de FastAPI responde **401** sin credenciales (comportamiento de FastAPI >= 0.122; el backend fija esta versión mínima); **401** también lo lanza `get_current_user_id` con token inválido/expirado; **403** queda solo para usuario no admin o sin permiso. Todos los tests y criterios ya están corregidos.
4. **`GET /admin/courses` no existe** (admin.py solo tiene POST/PATCH/DELETE de cursos) — el dashboard (005) debe crearlo; `GET /courses` público no sirve porque filtra inactivos.
5. **`DELETE /admin/enrollments` usa query params `email`+`course_id`** (no `enrollment_id`); email inexistente → 404 (no crea usuario). Eliminar curso con enrollments → **409** (ya implementado).
6. **`lib/api.ts#apiFetch`** asume `detail` string: con 422 de Pydantic (lista) mostraría `[object Object]` — spec 002 exige normalizarlo.
7. **`vite.config.ts` fantasma:** apareció abierto en el IDE pero **no existe en disco** (proyecto Next.js, no Vite) — era un buffer sin guardar; ignorarlo.

### Deuda ya conocida (del análisis, cubierta por 007)

`POST /videos/upload-url` sin auth · `GET /videos/download-url` por email+course_id sin JWT · `JWT_SECRET_KEY` con default inseguro · `backend/Dockerfile` con `COPY backend/ .env` (literal) · contenedores en modo dev (`pnpm dev`, `uvicorn --reload`) · CI solo frontend sin tests · `PRICE_MAP` con un solo `STRIPE_PRICE_ID` para 3 cursos · `lib/products.ts` vs `COURSE_SEED` desincronizados (IDs y precios distintos) · `typescript.ignoreBuildErrors: true` · `grant_enrollment` check-then-insert no seguro bajo concurrencia · URLs pre-firmadas de 900 s pueden expirar en lecciones largas · sin manejo de reembolsos en webhook · **cero pruebas automatizadas en todo el repo**.

## 5. Estado de las specs

| Spec | Tema | Estado |
|------|------|--------|
| 001 | Matriz de gaps visión-vs-realidad + roadmap 4 fases | borrador, revisada ✓ |
| 002 | Leads y cotización B2B manual (base para IA) | aprobada 2026-10-01 · 002-01/02/03 implementadas, resto en codificación |
| 003 | Labs (listado apps, detalle, YouTube, descarga) | aprobada 2026-10-01 (pendiente de codificar; va después de 002) |
| 004 | Cursos gratuitos en Academy | borrador, revisada ✓ |
| 005 | Dashboard admin `/admin` (UI completa) | borrador, revisada ✓ |
| 006 | Métricas de acceso (tracking + dashboard) | borrador, revisada ✓ |
| 007 | Endurecimiento y calidad (11 ítems a–k) | aprobada 2026-09-29 · **implementada completa** 2026-10-01 |
| 008 | Cotización por IA (Fase 4) | borrador, revisada ✓ |
| 009 | Infraestructura, despliegue y operación | borrador, revisada ✓ |
| 010 | Despliegue AWS: landing en S3 + backend en API Gateway + Lambda | aprobada 2026-12-18 · 010-01 a 010-07 implementadas |

**Aprobadas: 007 (2026-09-29), 002 y 003 (2026-10-01).** Las demás siguen en `borrador`. La aprobación del usuario es el gate antes de Codificación.

## 6. Próximo paso al retomar

### 6.1 HECHO (2026-10-01): vitest + tests de frontend

- Instalados: `vitest@^3`, `vite@^6` (fijados por el Node 18 local — vitest 4/vite 7 exigen Node 20+; en CI corre con Node 22 sin cambios), `@vitejs/plugin-react@^4`, `jsdom@^26`, `@testing-library/{react,dom,jest-dom,user-event}`. Ojo: `@vitejs/plugin-react@4` no puede cargar vite 7 (ESM puro), por eso `vite` queda fijado a `^6` como devDependency explícita.
- Creados `vitest.config.ts` (jsdom, alias `@` → raíz, `setupFiles`) y `vitest.setup.ts` (jest-dom + `IS_REACT_ACT_ENVIRONMENT` para React 19); script `"test": "vitest run"` en `package.json`.
- `components/academy/video-player.test.tsx`: 6 casos (los 4 de la spec 007 §9(j) + error al montar + refresco fallido mantiene la URL). jsdom no implementa `HTMLMediaElement`: `currentTime` mutable y `play()` mockeados vía `Object.defineProperty`; `vi.useFakeTimers()` en todos los tests del player.
- `academy-section.test.tsx` (2 casos, incluido `test_landing_academy_section_uses_backend_catalog` que cerraba el pendiente de 007(d)) y `course-detail.test.tsx` (3 casos: render de módulos/lecciones, error/reintento, cierre con Escape).
- Redacción de §8.10/§9(j) de la spec 007 ajustada a la semántica real (el refresco se programa solo desde `expires_at`); criterio (j) marcado como cumplido.
- CI: `frontend-checks` ejecuta `pnpm test` tras lint/typecheck.
- Verificado 2026-10-01 en esta máquina: `pnpm test` → 11/11, `pnpm run lint` y `pnpm typecheck` → 0 errores/avisos.

### 6.2 EN CURSO: codificar la spec 002 (sub-specs restantes)

- **002 y 003 aprobadas (2026-10-01)**; orden acordado: completar 002 antes de empezar 003. 004 requiere el ajuste `is_free` (BD) y 005 es la UI admin (incluye `is_free`/`stripe_price_id` en formularios de curso).
- **Hecho:** 002-01 (`POST /leads`, 12 tests), 002-02 (`GET /admin/leads`, 10 tests; `list_leads()`, `admin_router`, `from`/`to` como `Query(alias=...)`) y 002-03 (`GET /admin/leads/{id}`, 6 tests; `Quote`/`QuoteResponse`/`QuoteParamsResponse`/`LeadDetailResponse` con `from_attributes`, `get_lead_quote`/`get_lead_quote_params`). **Corrección aplicada (002-03):** la sub-spec decía "sin cotización → `quote_params: null`", pero todo lead nace con `quote_params` v1 (decisión §5.3) — corregido en la sub-spec y en el padre: sin cotización → `quote: null` con `quote_params` presente; ambos `null` solo en legado.
- **Siguiente sub-spec:** 002-04 (transiciones/asignación, `PATCH /admin/leads/{id}`), luego 002-05 (crear cotización + `Quote`/`ManualQuoteService`), 002-06 (consultar cotización), 002-07/08/09 (frontend: `LeadProvider` real, mapeo por id, normalización de errores 422 en `apiFetch`).
- Seguir TDD Vanilla: primero los casos de la sección 6 de cada sub-spec, luego el código. Fase 2 del roadmap de 001.
- **Bloqueo físico de Fase 1/009:** el backend **no tiene servidor de producción** (decisión del usuario, 009 §7).
- Limitaciones conocidas: la API admin aún no permite configurar `stripe_price_id` por curso (cae al `STRIPE_PRICE_ID` global); `CourseDetail` de la landing ya no muestra "Lo que aprenderás" (el backend no lo expone); la columna `webhook type` se guarda pero no se consulta; el CI no se ha ejecutado en GitHub.

### 6.3 NUEVO (2026-12-18): guía de specs + spec 010 (AWS S3 / API Gateway + Lambda)

- **`docs/specs/README.md`**: apartado de uso de specs (estados, gates, plantilla, checklist, flujo y comandos). Es el punto de entrada para cualquier sesión.
- **`docs/specs/010-despliegue-aws-s3-lambda.md`** (borrador, revisada): topología serverless en dos fases — **Fase A** landing en S3 + CloudFront (sin `basePath`), **Fase B** backend FastAPI en Lambda con Mangum detrás de API Gateway HTTP API (`$default`).
- **7 sub-specs** en `docs/specs/specs_funcionalidad/010-despliegue-aws/`: 010-01 frontend S3/CloudFront · 010-02 Lambda/Mangum · 010-03 API Gateway · 010-04 configuración/secretos/IAM · 010-05 base de datos · 010-06 CI/CD OIDC · 010-07 observabilidad/rollback.
- **Conflicto declarado:** la 010 reemplaza R3 y R4 de la 009 (GitHub Pages y contenedor). Al aprobar la 010 hay que actualizar 009 §5.1 y §5.2.
- **Siguiente paso:** las 7 sub-specs están implementadas; falta crear los stacks `frontend.yaml`, `backend.yaml`, `api.yaml`, `oidc.yaml` y `observability.yaml` en AWS y verificar los criterios de infraestructura pendientes.

### 6.4 HECHO (2026-12-18): spec 010 implementada de punta a punta

Cinco commits en `develop`, todos sincronizados con `origin/develop`:

| Commit | Contenido |
|---|---|
| `e955db2` | `feat[backend]`: adaptador Lambda con Mangum y empaquetado (010-02) |
| `57e731d` | `feat[infra]`: rol IAM de mínimo privilegio y configuración sin claves (010-03, 010-04) |
| `182b6f0` | `feat[backend]`: pool de base de datos acotado para Lambda (010-05) |
| `532808a` | `feat[ci]`: pipeline de despliegue a AWS con OIDC (010-06) |
| `93ef334` | `feat[infra]`: alarmas CloudWatch y rollback registrado (010-07) |

**Artefactos por sub-spec:**

| Sub-spec | Archivos | Verificación |
|---|---|---|
| 010-01 | `next.config.mjs`, `next.config.test.ts`, `infra/cloudformation/frontend.yaml`, `infra/cloudfront/rewrite-index.js`, `infra/scripts/deploy-frontend.sh` | 4 tests; build sin `/tonal-tech-landing` |
| 010-02 | `backend/lambda_handler.py`, `backend/scripts/init_db.py`, `backend/requirements-lambda.txt`, `infra/scripts/package-lambda.sh` | 10 tests; zip arm64 de 19 MB ejecutado desde el artefacto extraído |
| 010-03 | `infra/cloudformation/api.yaml`, `infra/scripts/deploy-api.sh` | 14 tests de plantilla y handler |
| 010-04 | `backend/config.py`, `backend/services/storage.py`, `infra/cloudformation/backend.yaml`, `infra/scripts/seed-parameters.sh` | 18 tests |
| 010-05 | `backend/services/persistence.py` (`build_engine`), validación SQLite en `prod` | 11 tests |
| 010-06 | `.github/workflows/deploy-aws.yml`, `infra/cloudformation/oidc.yaml` | 22 tests estructurales |
| 010-07 | `infra/cloudformation/observability.yaml`, `infra/scripts/rollback-lambda.sh`, `infra/scripts/rollback-frontend.sh` | 21 tests |

**Cambios de comportamiento que afectan al desarrollo local:**

- `init_db()` **ya no corre en el arranque**. Antes de `uvicorn` hay que ejecutar `python -m backend.scripts.init_db`.
- `AWS_ACCESS_KEY_ID` y `AWS_SECRET_ACCESS_KEY` son **opcionales**; sin ellas `boto3` usa la cadena por defecto (rol del Lambda en AWS, perfil local en dev).
- `ENVIRONMENT=prod` rechaza `PAYMENTS_MOCK=true`, `CORS_ORIGINS=*` y `DATABASE_URL` con SQLite.
- El engine usa `pool_size=1`, `max_overflow=0`, `pool_pre_ping` y `pool_recycle=300` en `staging`/`prod`; `StaticPool` solo para SQLite `:memory:`.
- Mangum devuelve 500 en texto plano; se añadió un manejador global que responde `{"detail": "Internal Server Error"}` en JSON.
- `out/`, `build/`, `tsconfig.tsbuildinfo` y los `__pycache__/*.pyc` dejaron de versionarse.

**Trampas encontradas (no repetirlas):**

1. `Timeout: !Ref Timeout` en CloudFormation se parsea como diccionario; validar el parámetro (`Default`/`MaxValue`), no la propiedad resuelta.
2. SQLAlchemy fusiona `connect_args` en el closure del pool, no en `dialect.create_connect_args`.
3. `StaticPool` en SQLite comparte una conexión entre hilos y rompe los tests de concurrencia.
4. PyYAML parsea la clave `on:` de GitHub Actions como booleano `True`; leer `workflow[True]` con respaldo en `workflow["on"]`.
5. El preflight de Starlette exige `Access-Control-Request-Method` además de `Origin`.
6. El 401 de `/admin/*` usa el mensaje de `HTTPBearer` (`Not authenticated`), no el de `auth.py`.

**Pendiente real (nada de esto está hecho):**

1. Crear los 5 stacks en AWS en este orden: `frontend.yaml` → `backend.yaml` → `api.yaml` → `oidc.yaml` → `observability.yaml`.
2. Sembrar los secretos con `infra/scripts/seed-parameters.sh` antes de desplegar `backend.yaml` (el Lambda los lee en runtime con `ssm:GetParameters`; no se inyectan en el despliegue).
3. Configurar las 8 variables y 5 secrets por environment en GitHub Actions (`infra/README.md` §9).
4. Ejecutar el pipeline y verificar los criterios de infraestructura abiertos de 010-01, 010-03, 010-04, 010-06 y 010-07.
5. Decidir el pooler de PostgreSQL (RDS Proxy, Aurora Serverless v2 o externo) antes de producción.
6. Actualizar 009 §5.1 y §5.2, que siguen describiendo GitHub Pages y contenedores.
7. Retirar `deploy.yml` (GitHub Pages) cuando AWS esté verificado; hoy se conserva como respaldo.
8. `actionlint` no está instalado y el gate rechazó descargarlo: la validación del workflow es estructural, no con el linter oficial.

### 6.5 HECHO (2026-12-21): T02 — condiciones de DNS y certificados

- `infra/cloudformation/api.yaml` y `frontend.yaml`: `AllowedPattern` en `DomainName` (sin espacios) y en `CertificateArn` (ARN de ACM con región y cuenta válidas; en `frontend.yaml` solo `us-east-1`, que es la única región que acepta CloudFront). Reglas `DomainAndCertificate` (dominio y certificado juntos) y, en `api.yaml`, `ZoneRequiresDomain` (`HostedZoneId` exige `DomainName`).
- `HasCustomDomain` pasa a exigir dominio **y** certificado; `HasHostedZone` exige además la zona. Así ninguna combinación incompleta llega a crear un recurso a medias.
- `backend/tests/test_api_gateway_template.py`: dos tests parametrizados sobre ambas plantillas que evalúan las reglas y condiciones en las 8 (api) y 4 (frontend) combinaciones, y validan los `AllowedPattern` contra ARNs reales e inválidos.
- Verificado 2026-12-21: `cfn-lint` 1.64.0 sobre las cinco plantillas → **0 hallazgos, exit 0**; `pytest backend/tests` → **202 passed**; `pnpm run lint`, `pnpm typecheck` → 0; `pnpm test` → **15 passed**.
- `cfn-lint` quedó instalado en `.venv/` (no es dependencia del repo): `.venv/bin/cfn-lint infra/cloudformation/*.yaml`.

### 6.6 HECHO (2026-12-21): T03 — plantillas y flujo validados con los linters oficiales

- `actionlint` 1.7.7 descargado a `/tmp/actionlint` (autorizado por el usuario; no vive en el repo) y `shellcheck` 0.12.0 vía `shellcheck-py` en `.venv/bin`. Con `PATH="$PWD/.venv/bin:$PATH"` actionlint activa su regla de shell.
- Primer pase con shellcheck activo: **2 avisos SC2337** en `deploy-aws.yml` (líneas 305 y 330), `echo "${VAR}" | grep -q ...` bajo `pipefail` con riesgo de SIGPIPE. Corregidos con herestring: `grep -q '"status":"ok"' <<< "${PAYLOAD}"` y `grep -qi "access-control-allow-origin" <<< "${HEADERS}"`.
- Revisión del cambio OIDC (`1a53372`): el `sub` pasó de `ref:refs/heads/main` a `environment:${Environment}`, los jobs que tocan AWS declaran `environment:` y `if: github.ref == 'refs/heads/main'`, y `package-lambda` no configura credenciales. `deploy-lambda` y `smoke` quedan acotados de forma transitiva por `needs` (un job con dependencia omitida se omite); si algún día se quita el `if` de `deploy-frontend`, ese acotamiento se pierde.
- Verificado 2026-12-21: `actionlint` sobre los 2 workflows → **0 errores, exit 0**; `cfn-lint` sobre las 5 plantillas → **0 hallazgos, exit 0**; `pytest backend/tests` → **202 passed** (30 de `test_ci_workflow.py`); `pnpm run lint`, `pnpm typecheck` → 0; `pnpm test` → **15 passed**.
- `pyflakes` sigue sin instalarse, así que la regla de Python de actionlint no corre; los workflows no tienen pasos de Python inline, solo `pytest`, así que no aplica.
- T03 cerrada. Siguiente: T04 (PostgreSQL y conectividad de staging).

### 6.7 HECHO (2026-12-21): T04 — presupuesto de conexiones y conectividad documentados

- `infra/README.md` §8 se amplía con §8.1 (base aislada por ambiente y su secreto), §8.2 (conectividad de Lambda, del ejecutor de migraciones y del pooler, con el requisito de NAT o VPC endpoint) y §8.3 (presupuesto de conexiones: 10 de Lambda + 2 de migraciones + 3 administrativas = 15 sobre `max_connections=100`).
- `backend/tests/test_engine_lambda.py`: `test_connection_budget_fits_postgres_max_connections` comprueba que `pool_size + max_overflow` por contenedor es 1 y que el total cabe en `max_connections`; `test_runbook_documents_pooler_and_migration_executor` falla si el runbook pierde el pooler, el comando de migración o el presupuesto. La sub-spec 010-05 pasa a 14 casos.
- Verificado 2026-12-21: `pytest backend/tests/test_engine_lambda.py` → **14 passed**.
- Lo que sigue sin poder hacerse aquí: crear la instancia, el pooler y las subredes en AWS. T04 queda cerrada en su parte verificable; la creación real es T05 en adelante.

### 6.8 HECHO (2026-12-21): T05 — artefacto arm64 limpio y parámetros comprobados

- **Defecto encontrado y corregido:** el zip incluía `backend/.pytest_cache/` (con `lastfailed` y `nodeids`, que filtran nombres de tests) y `backend/requirements-dev.txt`. `infra/scripts/package-lambda.sh` ahora excluye `.pytest_cache`, `.mypy_cache`, `.ruff_cache` y `requirements-dev.txt`, además de lo que ya excluía.
- Artefacto verificado: `PYTHON_BIN=.venv/bin/python ./infra/scripts/package-lambda.sh /tmp/lambda-t05b.zip` → **19 MB**, y `unzip -l` no muestra `backend/.env*`, `backend/tests`, `.pytest_cache` ni `requirements-dev.txt`.
- `backend/tests/test_lambda_handler.py`: `test_lambda_package_excludes_development_artifacts` falla si el script deja de excluirlos; `test_seed_parameters_matches_ssm_paths` comprueba que los cinco `put_param` de `seed-parameters.sh` coinciden con `SSM_PARAMETER_PATHS` de `backend/config.py`, que el tipo es `SecureString`, que usa `--overwrite` y que el script nunca imprime el valor.
- `infra/README.md` §5.1 documenta la creación de los buckets de artefactos y vídeos con bloqueo de acceso público, y el comando de comprobación del zip sin imprimir valores.
- Verificado 2026-12-21: `pytest backend/tests` → **206 passed**; `cfn-lint` → 0; `actionlint` → 0; `pnpm run lint`, `pnpm typecheck` → 0; `pnpm test` → **15 passed**.
- Sigue pendiente en AWS: crear los buckets, subir el zip y sembrar los cinco `SecureString`. T05 queda cerrada en su parte verificable.

### 6.9 EN CURSO (2026-12-21): T06 bloqueada por falta de credenciales AWS

- `aws sts get-caller-identity` → `Unable to locate credentials`; no hay `~/.aws` ni variables `AWS_*`. T06 a T13 requieren una cuenta real y no se pueden ejecutar en esta máquina.
- Lo verificable sin AWS quedó cubierto con `backend/tests/test_frontend_template.py` (23 tests): bloqueo de acceso público en el bucket, política que solo admite el principal de CloudFront con `AWS:SourceArn`, `redirect-to-https`, `CustomErrorResponses` 403/404 hacia `/404.html` con TTL 0, OAC con sigv4, `DefaultRootObject`, nombre de bucket por ambiente, `SiteUrl` en HTTPS en ambas ramas y la política de caché.
- La función de reescritura se **ejecuta** con Node 24 en 8 rutas (`/`, `/academy/`, `/success/`, `/academy`, `/no-existe/`, `/404.html`, `/_next/static/chunk.js`, `/logo.jpg`) en vez de buscar cadenas en el fuente. Además se comprueba que el código inline de la plantilla coincide con `infra/cloudfront/rewrite-index.js`.
- Se comprueba que `out/` contiene `index.html`, `academy/index.html`, `success/index.html` y `404.html`; el test se omite si `out/` no está generado.
- Verificado 2026-12-21: `pytest backend/tests` → **229 passed**; `cfn-lint` → 0; `actionlint` → 0; `pnpm run lint`, `pnpm typecheck` → 0; `pnpm test` → **15 passed**.
- **Bloqueo:** para cerrar T06 hay que crear el stack `frontend.yaml` en una cuenta AWS y comprobar HTTPS 200 en `/`, `/academy/` y `/success/`, 404 en ruta inexistente y rechazo de lectura pública directa en S3.

### 6.10 HECHO PARCIAL (2026-12-21): T06 ejecutada contra Floci 2.2.0

Floci escucha en `http://localhost:4566` (health `floci-always-free` 2.2.0, edición community) con `cloudformation`, `s3`, `cloudfront`, `iam`, `route53`, `acm`, `lambda` y `apigatewayv2` en `running`. Credenciales de prueba `AWS_ACCESS_KEY_ID=test` / `AWS_SECRET_ACCESS_KEY=test`, cuenta `000000000000`.

**Verificado de verdad contra el emulador** (`create-stack` con `Environment=staging`):

| Comprobación | Resultado |
|---|---|
| `create-stack` | `CREATE_COMPLETE`; 5 recursos `CREATE_COMPLETE` |
| `get-public-access-block` | los 4 flags en `true` |
| `get-bucket-policy` | un statement, principal `cloudfront.amazonaws.com`, `AWS:SourceArn` resuelto a `arn:aws:cloudfront::000000000000:distribution/EMR40DHLAYVC82` |
| `get-bucket-versioning` | `Enabled` |
| `get-distribution-config` | `DefaultRootObject: index.html`, `redirect-to-https`, errores 403 y 404 hacia `/404.html` con TTL 0 |
| `Outputs` | `BucketName`, `DistributionId`, `DistributionDomainName` y `SiteUrl` en `https://` |
| `s3 sync out/` | 200 objetos subidos sin error |

**No verificable en Floci — limitaciones del emulador, no defectos de la plantilla:**

1. **CloudFront no sirve HTTP:** `emr40dhlayvc82.cloudfront.net` no resuelve por DNS (`getent hosts` vacío), así que los 200 de `/`, `/academy/` y `/success/` y el 404 de ruta inexistente no se pudieron comprobar.
2. **S3 no aplica el bloqueo público:** `GET` anónimo a `http://localhost:4566/tonal-tech-landing-staging/index.html` devolvió **200**. Se creó un bucket de control `control-sin-bloqueo` sin bloqueo ni política y también devolvió **200**, así que la prueba no discrimina y no sirve como evidencia. Confirma la advertencia ya registrada en T03: Floci acepta configuraciones inválidas.
3. **`AWS::CloudFront::Function` no se materializa:** el recurso reporta `CREATE_COMPLETE`, pero `describe-function` responde `NoSuchFunctionExists` y `list-functions` viene vacío; `FunctionAssociations` vuelve con `Quantity: 0`. La reescritura queda cubierta solo por la ejecución con Node de `test_frontend_template.py`.

**Limpieza:** `delete-stack` de `tonal-frontend-staging` (ya no existe) y borrado de `control-sin-bloqueo` y de los objetos de `tonal-tech-landing-staging`. Los buckets preexistentes `demo-boto3`, `mi-bucket` y `awslambda-us-east-1-tasks` no se tocaron.

**Conclusión:** T06 sigue **abierta**. Floci valida que la plantilla se despliega y que la configuración declarada llega al bucket y a la distribución, pero no puede acreditar los tres criterios de aceptación (HTTPS 200/404 y rechazo de lectura pública).

### 6.11 HECHO (2026-12-21): T06 cerrada con Floci en modo estricto

`infra/scripts/verify-frontend-floci.sh` (script del usuario) arranca un contenedor desechable con `FLOCI_SERVICES_IAM_ENFORCEMENT_ENABLED=true`, `FLOCI_SERVICES_S3_ENFORCE_AUTH=true`, `FLOCI_TLS_ENABLED=true` y `FLOCI_TLS_SELF_SIGNED=true`, y usa el alias `<id>.cloudfront.localhost` con el CA extraído del contenedor. Resultado: **12 PASS, 0 FAIL, 3 SKIP**.

Los tres límites de §6.10 quedan resueltos: HTTPS `/` y `/404.html` → 200, `/no-existe/` → 404, HTTP/2 negociado, GET anónimo → 403, ACL y política públicas rechazadas. Los 3 SKIP son la limitación conocida de `AWS::CloudFront::Function`: CloudFormation no la materializa (aunque `create-function` sí funciona) y Floci no la evalúa en el request, así que `/academy/` y `/success/` devuelven 404. La reescritura sigue cubierta por la ejecución con Node en `test_frontend_template.py`.

**T06 cerrada.** Los criterios de aceptación quedan acreditados salvo la reescritura de rutas, que depende de una limitación del emulador y está cubierta por pruebas unitarias.

### 6.12 EN CURSO (2026-12-21): T07 — Lambda y API Gateway en staging

- Escrito `infra/scripts/verify-backend-floci.sh` (sintaxis validada con `bash -n`), con el mismo patrón que el de frontend: Floci estricto en el puerto 4569, PostgreSQL 16 en otro contenedor para que la persistencia sobreviva a un arranque en frío, siembra de los cinco `SecureString` con `seed-parameters.sh`, creación de los stacks `backend.yaml` y `api.yaml`, y comprobación de alias, rol, ausencia de claves estáticas, `GET /`, `GET /courses`, `OPTIONS` y persistencia de `POST /leads` antes y después de recrear el Lambda.
- Floci **sí invoca Lambda**: una función de prueba en python3.12 arm64 devolvió `{"statusCode": 200, "body": "hola"}`. El zip real del backend pesa 19 MB.
- **Bloqueo:** el gate de auto mode rechazó escribir parámetros SSM en el endpoint local, y el Lambda no arranca sin ellos (`main.py` llama `get_settings()` al importar y en Lambda exige los cinco parámetros). Falta autorización explícita para ejecutar el script completo.
- Queda una función de prueba `prueba-floci` en el Floci del puerto 4566: el gate rechazó borrarla.

### 6.13 HECHO (2026-12-21): T07 cerrada con Floci

`infra/scripts/verify-backend-floci.sh` desplegó `backend.yaml` y `api.yaml` en Floci y ejerció la API de verdad. Dos modos, ambos sin fallos:

| Modo | Resultado |
|---|---|
| `FLOCI_VERIFY_IAM_ENFORCEMENT=true` (por defecto) | **10 PASS, 0 FAIL, 2 SKIP** |
| `FLOCI_VERIFY_IAM_ENFORCEMENT=false` | **16 PASS, 0 FAIL, 0 SKIP** |

Acreditado en ambos: cinco `SecureString` creados por `seed-parameters.sh`, zip publicado en el bucket de artefactos, stack backend en `CREATE_COMPLETE`, alias `live` apuntando a la versión 1, política del rol limitada a los cinco parámetros, ausencia de claves estáticas y stack de API en `CREATE_COMPLETE`.

Con enforcement desactivado, además: `GET /` → 200 con `{"status":"ok"}`, `GET /courses` → 200, `OPTIONS` con `access-control-allow-origin` para el origen de staging, y `POST /leads` persistiendo entre invocaciones (1 → 2) y tras recrear el Lambda (2 → 3) contra PostgreSQL 16 real.

**Tres defectos reales encontrados y corregidos:**

1. `infra/scripts/seed-parameters.sh` y `rollback-lambda.sh` usaban `--no-cli-pager`, que solo existe en awscli v2. Sustituido por `AWS_PAGER=""`, portable en v1 y v2.
2. `infra/scripts/package-lambda.sh` excluía `*.dist-info/*` del zip. Sin esa metadata el Lambda fallaba al importar con `No package metadata was found for email-validator`. Eliminada la exclusión; el zip pasa de 19 a 20 MB, muy por debajo del límite de 50 MB.
3. El zip debe coincidir con la arquitectura: la plantilla declara `arm64` y el host es x86_64, así que la verificación local empaqueta con `LAMBDA_PLATFORM=manylinux2014_x86_64`. En AWS el zip debe ser aarch64.

**Detalles del arnés:** Floci necesita `-v /var/run/docker.sock` para lanzar contenedores Lambda; la API se alcanza por `/_aws/execute-api/<id>/$default` porque el host `execute-api` no resuelve; el Lambda recibe `AWS_ENDPOINT_URL` apuntando al contenedor de Floci, inyectado solo por el script; PostgreSQL y Floci comparten la red `tonal-verify` porque el puerto publicado no es alcanzable entre contenedores; el esquema se crea con `backend.scripts.init_db`, que no corre por invocación.

**Limitación de Floci:** con IAM estricto deniega `ssm:GetParameters` porque evalúa el recurso como `parameter/*` y no contra los ARN concretos, así que el Lambda no arranca y los contratos HTTP se omiten. La política del rol se verifica de forma declarativa con `get-role-policy`.

**T07 cerrada.** Siguiente: T08.

### 6.11 HECHO (2026-12-21): T06 verificada en Floci en modo estricto

Floci 2.2.0 trae opciones que no estaban en el `compose.yaml` y que cambian el resultado de T06. Se descubrieron leyendo el binario (`grep -ao 'FLOCI_[A-Z0-9_]*'`):

| Variable | Efecto | Por defecto |
|---|---|---|
| `FLOCI_SERVICES_IAM_ENFORCEMENT_ENABLED` | rechaza ACL y política de bucket públicas con `AccessDenied` | `false` |
| `FLOCI_SERVICES_S3_ENFORCE_AUTH` | exige firma en el data plane; GET anónimo devuelve 403 | `false` |
| `FLOCI_TLS_ENABLED` + `FLOCI_TLS_SELF_SIGNED` | sirve HTTPS/2 con un CA local efímero | `false` |
| `floci.services.cloudfront.domain-suffix` | publica el alias `<id>.cloudfront.localhost`, que resuelve a `::1` | `cloudfront.localhost` |

**Los tres puntos de 6.10, revisados:**

1. **CloudFront HTTP: resuelto.** El dominio `*.cloudfront.net` sigue sin resolver, pero el alias `<id>.cloudfront.localhost` resuelve por DNS y el certificado lo cubre. Con `--cacert` del CA extraído de `/app/data/tls/floci-root-ca.crt`: `GET /` → **200**, `GET /404.html` → **200**, `GET /no-existe/` → **404**, negociación **HTTP/2** y `ssl_verify_result=0`.
2. **Bloqueo público de S3: resuelto en lo verificable.** Con `IAM_ENFORCEMENT=true`, `PutBucketAcl --acl public-read` y `PutBucketPolicy` con `Principal: "*"` devuelven **AccessDenied**. Con `S3_ENFORCE_AUTH=true`, el GET anónimo a `index.html` devuelve **403** y el GET firmado **200**. Limitación residual: `enforce-auth` es global, así que un bucket de control sin bloqueo también daría 403; la prueba no discrimina por bucket, pero sí acredita que el sitio no es legible de forma anónima y que el bucket no puede hacerse público.
3. **`AWS::CloudFront::Function`: sigue sin resolverse.** La API sí funciona (`create-function`, `publish-function` y `describe-function` responden, `list-functions` devuelve 1), pero el provider de CloudFormation no materializa el recurso y el request path no evalúa la función: tras asociarla con `update-distribution`, `/academy/` y `/success/` siguen en 404. `test-function` responde con un error vacío (no implementado). La reescritura queda cubierta por la ejecución con Node de `test_frontend_template.py`.

**Script reproducible:** `infra/scripts/verify-frontend-floci.sh` arranca un contenedor desechable en el puerto 4568 con el modo estricto, despliega el stack, sube `out/` y comprueba todo lo anterior. Verificado 2026-12-21: **12 PASS, 0 FAIL, 3 SKIP, exit 0**; `shellcheck` → 0 hallazgos. Los 3 SKIP son las limitaciones del punto 3.

**Estado de T06:** los criterios de HTTPS 200 en `/`, 404 en ruta inexistente y rechazo de lectura pública quedan acreditados en Floci. Sigue abierta solo por los 200 de `/academy/` y `/success/`, que dependen de una función que el emulador no ejecuta; en AWS real los cubre `test_frontend_template.py` y la asociación declarada en la plantilla.

### Comandos de verificación rápida

```bash
cd /home/danh/Documentos/PROYECTOS/LandingPage
ls docs/specs/                    # deben existir 001..010
pnpm typecheck                    # frontend (script en package.json)
pnpm run lint                     # 0 errores/0 avisos
pnpm test                         # 15 passed a 2026-12-18 (vitest)
# backend: venv local en .venv/ (raíz, ignorado por git); recrear con: python3 -m venv .venv && .venv/bin/pip install -r backend/requirements-dev.txt
.venv/bin/python -m pytest backend/tests -q   # 177 passed a 2026-12-18
python -m backend.scripts.init_db             # obligatorio antes de uvicorn (ya no corre en startup)
```

## 7. Cómo retomar esta sesión

Al volver, indicar: *"Retomamos tonal-tech-landing"* y referenciar este archivo (`docs/HANDOFF.md`). Si solo se necesita contexto mínimo, leer `docs/COMPACT.md`.

**Orden de lectura sugerido:** 001 (mapa completo) → la spec que se vaya a implementar → `docs/ANALISIS-PROYECTO.md` §6 (los 14 riesgos).

**Referencias cruzadas:** las specs 002–009 se citan entre sí; si se modifica una, revisar las que la referencian (p. ej. 002 es base de 005, 006 y 008).
