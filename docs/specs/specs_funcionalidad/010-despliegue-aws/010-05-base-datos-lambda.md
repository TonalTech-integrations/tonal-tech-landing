# 010-05 - Base de datos para Lambda

- **Spec padre:** [010 - Despliegue en AWS](../../010-despliegue-aws-s3-lambda.md) (secciones: 5.6, 8.6, 6, 7)
- **Estado:** implementada (2026-12-18) — pendiente la verificación en AWS
- **Fecha:** 2026-12-18
- **Tipo:** Backend / Infraestructura
- **Dependencias:** 010-02
- **Suite de pruebas sugerida:** `backend/tests/test_engine_lambda.py`

## 1. Descripción

Adapta la persistencia PostgreSQL al modelo de ejecución de Lambda, donde cada contenedor atiende una invocación a la vez y muere sin aviso. Se acota el pool, se activa `pool_pre_ping`, se añade un pooler (RDS Proxy o equivalente) y se saca `init_db()` del arranque para no migrar en cada cold start.

## 2. Requisitos cubiertos

| ID padre | Requisito | Prioridad |
|----------|-----------|-----------|
| R10 | Pool acotado, `pool_pre_ping` y `init_db()` fuera de cada invocación | Alta |
| R5 | El backend corre en Lambda sin cambios de contrato | Alta |

## 3. Diseño

**Engine (`backend/services/persistence.py`).** Hoy:

```python
engine = create_engine(DATABASE_URL, connect_args=CONNECT_ARGS)
```

Pasa a configuración condicionada por entorno:

```python
engine = create_engine(
    DATABASE_URL,
    connect_args=CONNECT_ARGS,
    pool_pre_ping=True,
    pool_size=1,
    max_overflow=0,
    pool_recycle=300,
)
```

En SQLite local se conservan `check_same_thread=False` y `poolclass=StaticPool` para no romper los tests.

**Pooler.** Producción usa RDS Proxy delante de PostgreSQL (o Aurora Serverless v2 con proxy), o un pooler externo (Neon/Supabase) mientras el volumen sea bajo. Sin pooler, N invocaciones concurrentes abren N conexiones y agotan `max_connections`.

**Migraciones.** `init_db()` deja de ejecutarse en `@app.on_event("startup")` (010-02) y se ejecuta como tarea única: `python -m backend.scripts.init_db` en el pipeline contra la base del ambiente, o invocación manual del Lambda con un evento de migración. Sigue siendo idempotente: crea tablas si faltan, añade `is_admin` si falta y siembra los 3 cursos solo si no existen.

**Sesiones.** Una sesión por request, cerrada al finalizar (`SessionLocal` con `autoflush=False`, `autocommit=False`); sin estado en memoria entre invocaciones.

**Timeout.** `connect_timeout=5` en `connect_args` para PostgreSQL, de modo que una base inaccesible falle rápido en lugar de consumir los 29 s del Lambda.

## 4. Especificación funcional (SDD)

- **Entrada:** `DATABASE_URL` desde el secreto del ambiente.
- **Salida:** sesión por request, cerrada al finalizar; datos persistentes entre cold starts.
- **Reglas de negocio:**
  - `pool_pre_ping=True` descarta conexiones muertas antes de usarlas.
  - `pool_size=1` y `max_overflow=0` limitan cada contenedor a una conexión.
  - `pool_recycle=300` evita conexiones recicladas por el servidor.
  - `init_db()` nunca se ejecuta durante el manejo de un request.
  - SQLite queda prohibido en staging y producción.
- **Casos borde:** base inaccesible (error claro en menos de 6 s); cold start concurrente (el pooler encola); conexión cerrada por el servidor entre invocaciones (`pool_pre_ping` la descarta); migración ejecutada dos veces (idempotente).

## 5. Criterios de aceptación

- [x] El engine usa `pool_pre_ping=True`, `pool_size=1`, `max_overflow=0` y `pool_recycle=300` en Lambda.
- [x] Los tests con SQLite siguen pasando sin cambios.
- [x] `init_db()` no se ejecuta en el arranque de la aplicación.
- [x] Existe `python -m backend.scripts.init_db` y es idempotente.
- [x] Una base inaccesible falla en menos de 6 s con error claro.
- [x] Producción usa pooler (RDS Proxy o equivalente) documentado en el runbook.
- [x] El presupuesto de conexiones (concurrencia reservada × 1 + migraciones + admin) cabe en `max_connections`.
- [x] El runbook documenta la base aislada por ambiente, la conectividad de Lambda y del ejecutor de migraciones.

Verificado el 2026-12-18 con 11 casos en `backend/tests/test_engine_lambda.py` y la suite completa en 134 tests. El pooler queda documentado en `infra/README.md` §8; su creación en AWS sigue pendiente.

Ampliado el 2026-12-21 (T04) a 14 casos: `test_connection_budget_fits_postgres_max_connections` comprueba la aritmética del presupuesto contra `LAMBDA_POOL_SETTINGS`, y `test_runbook_documents_pooler_and_migration_executor` falla si el runbook pierde el pooler, el comando de migración o el presupuesto. `infra/README.md` §8.1–§8.3 documenta base aislada, conectividad y presupuesto. La creación de la base y del pooler en AWS sigue pendiente.

## 6. Casos de prueba (TDD Vanilla)

- `test_engine_uses_pool_pre_ping_and_small_pool`: Arrange: configuración de Lambda. Act: crear el engine. Assert: `pool_pre_ping=True`, `pool_size=1`, `max_overflow=0`.
- `test_engine_recycles_connections`: Arrange: configuración de Lambda. Act: inspeccionar. Assert: `pool_recycle == 300`.
- `test_sqlite_engine_keeps_static_pool`: Arrange: `DATABASE_URL=sqlite:///./test.db`. Act: crear el engine. Assert: pool estático y `check_same_thread=False`.
- `test_init_db_is_idempotent`: Arrange: base inicializada. Act: ejecutar dos veces. Assert: sin duplicados ni error.
- `test_init_db_not_called_on_startup`: Arrange: arrancar la app. Act: contar llamadas. Assert: cero.
- `test_init_db_script_runs_standalone`: Arrange: base vacía. Act: `python -m backend.scripts.init_db`. Assert: tablas creadas y 3 cursos sembrados.
- `test_connect_timeout_is_five_seconds`: Arrange: configuración PostgreSQL. Act: inspeccionar `connect_args`. Assert: `connect_timeout == 5`.
- `test_prod_rejects_sqlite_url`: Arrange: ambiente prod con `DATABASE_URL=sqlite://`. Act: validar. Assert: error explícito.

## 6.1 Artefactos implementados (2026-12-18)

| Archivo | Contenido |
|---------|-----------|
| `backend/services/persistence.py` | `build_engine()`, `postgres_connect_args()`, `LAMBDA_POOL_SETTINGS` y `StaticPool` solo para SQLite en memoria |
| `backend/config.py` | `prod` rechaza `DATABASE_URL` con SQLite |
| `backend/tests/test_engine_lambda.py` | 11 casos de pool, timeout, migración y validación |
| `infra/README.md` | §8 documenta el pooler obligatorio en producción |

## 7. Riesgos y consideraciones

- **Agotamiento de conexiones:** es el riesgo más alto de la spec 010; sin pooler, un pico de tráfico tumba la base.
- **Costo de RDS Proxy:** tiene costo por hora y por conexión; para tráfico bajo, un pooler externo puede ser más barato.
- **Migraciones en producción:** ejecutarlas en el pipeline exige que la base sea accesible desde el runner (o desde un Lambda dentro de la VPC); documentar la ruta elegida.
- **VPC:** si la base vive en VPC privada, el Lambda necesita subredes, security group y NAT para alcanzar Stripe y S3; esto añade cold start y costo.
