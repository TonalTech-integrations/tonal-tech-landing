# Infraestructura de despliegue (AWS)

Artefactos de la [spec 010](../docs/specs/010-despliegue-aws-s3-lambda.md). Esta carpeta concentra todo lo que no es código de aplicación, para que el despliegue no dependa de pasos manuales dispersos.

```
infra/
├── cloudformation/
│   ├── frontend.yaml          # bucket S3 privado + CloudFront + OAC + funcion de reescritura
│   ├── backend.yaml           # Lambda + rol IAM de minimo privilegio
│   ├── api.yaml               # HTTP API con ruta $default sobre el Lambda
│   ├── oidc.yaml              # rol OIDC para GitHub Actions
│   └── observability.yaml     # topic SNS + alarmas de CloudWatch
├── cloudfront/
│   └── rewrite-index.js       # copia legible de la funcion viewer-request
└── scripts/
    ├── deploy-frontend.sh     # build + s3 sync + invalidacion
    ├── deploy-api.sh          # stack de API Gateway + smoke test
    ├── seed-parameters.sh     # parametros SecureString en SSM
    ├── package-lambda.sh      # zip del backend para AWS Lambda
    ├── rollback-lambda.sh     # mueve el alias live a la version anterior
    └── rollback-frontend.sh   # restaura releases/<sha> e invalida CloudFront
```

## 1. Crear la infraestructura (una sola vez por ambiente)

```bash
aws cloudformation deploy \
  --template-file infra/cloudformation/frontend.yaml \
  --stack-name tonal-tech-landing-staging \
  --parameter-overrides Environment=staging \
  --capabilities CAPABILITY_IAM
```

Con dominio propio:

```bash
aws cloudformation deploy \
  --template-file infra/cloudformation/frontend.yaml \
  --stack-name tonal-tech-landing-prod \
  --parameter-overrides \
    Environment=prod \
    DomainName=www.example.com \
    CertificateArn=arn:aws:acm:us-east-1:123456789012:certificate/xxxx \
  --capabilities CAPABILITY_IAM
```

El certificado ACM debe estar en `us-east-1` (requisito de CloudFront).

## 2. Leer las salidas

```bash
aws cloudformation describe-stacks \
  --stack-name tonal-tech-landing-staging \
  --query 'Stacks[0].Outputs' \
  --output table
```

Salidas: `BucketName`, `DistributionId`, `DistributionDomainName`, `SiteUrl`.

## 3. Desplegar el sitio

```bash
BUCKET=tonal-tech-landing-staging \
DISTRIBUTION_ID=EXXXXXXXXXXXXX \
NEXT_PUBLIC_API_BASE_URL=https://api.example.com \
./infra/scripts/deploy-frontend.sh
```

El script construye `out/`, sincroniza `_next/static/` con caché inmutable, sincroniza el resto con `--delete` y caché corta, e invalida `/*`.

## 4. Verificar

```bash
curl -sI https://<DistributionDomainName>/ | head -1        # 200
curl -sI https://<DistributionDomainName>/academy/ | head -1 # 200
curl -sI https://<DistributionDomainName>/no-existe/ | head -1 # 404
```

## 5. Empaquetar el backend para Lambda

```bash
PYTHON_BIN=.venv/bin/python ./infra/scripts/package-lambda.sh
```

Genera `build/lambda.zip` (arm64, Python 3.12) con `backend/` y las dependencias de `backend/requirements-lambda.txt`. Excluye `backend/tests`, `.env*`, `__pycache__`, `*.pyc`, `.pytest_cache`, `requirements-dev.txt` y el `Dockerfile`. Falla si el zip supera 50 MB.

Variables opcionales: `LAMBDA_PLATFORM` (por defecto `manylinux2014_aarch64`), `LAMBDA_PY_VERSION` (por defecto `3.12`) y `PYTHON_BIN`.

Verificación local del artefacto (plataforma x86_64):

```bash
LAMBDA_PLATFORM=manylinux2014_x86_64 LAMBDA_PY_VERSION=3.14 \
  PYTHON_BIN=.venv/bin/python ./infra/scripts/package-lambda.sh /tmp/lambda-local.zip
```

### 5.1 Buckets de artefactos y vídeos

`backend.yaml` recibe `CodeBucket` y `VideosBucketName` como parámetros; no los crea. Antes de desplegar el stack hay que crearlos por ambiente:

```bash
aws s3 mb "s3://tonal-tech-artifacts-staging"
aws s3 mb "s3://tonal-tech-videos-staging"
aws s3api put-public-access-block \
  --bucket tonal-tech-artifacts-staging \
  --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
```

`CodeBucket` guarda el zip del backend; el rol OIDC solo escribe en `backend/*`. `VideosBucketName` es el bucket que el Lambda lee y escribe con URLs prefirmadas, por eso nunca se hace público.

Comprobación del artefacto antes de subirlo, sin imprimir valores:

```bash
unzip -l build/lambda.zip | grep -E "backend/(\.env|tests/|\.pytest_cache|requirements-dev)" && exit 1 || echo "artefacto limpio"
```

## 6. Desplegar la API (API Gateway + Lambda)

```bash
ENVIRONMENT=staging \
LAMBDA_FUNCTION_NAME=tonal-tech-backend-staging \
./infra/scripts/deploy-api.sh
```

El script resuelve el ARN del Lambda, despliega `infra/cloudformation/api.yaml` y ejecuta un smoke test de `GET /`.

Con dominio propio:

```bash
ENVIRONMENT=prod \
LAMBDA_FUNCTION_NAME=tonal-tech-backend-prod \
DOMAIN_NAME=api.example.com \
CERTIFICATE_ARN=arn:aws:acm:us-east-1:123456789012:certificate/xxxx \
HOSTED_ZONE_ID=Z0123456789ABCDEFGHIJ \
./infra/scripts/deploy-api.sh
```

La plantilla crea la HTTP API, la integración `AWS_PROXY` con payload 2.0, la ruta `$default`, el stage `$default` con auto-deploy, el permiso de invocación acotado a la API y el log group de acceso con retención de 14 días. CORS queda desactivado en el gateway: lo emite `CORSMiddleware` de FastAPI.

## 7. Secretos y rol IAM

Los secretos viven en SSM Parameter Store como `SecureString`:

```bash
ENVIRONMENT=staging \
STRIPE_SECRET_KEY=... STRIPE_WEBHOOK_SECRET=... STRIPE_PRICE_ID=... \
JWT_SECRET_KEY=... DATABASE_URL=... \
./infra/scripts/seed-parameters.sh
```

Crea `/tonal-tech/<ambiente>/{stripe/secret-key,stripe/webhook-secret,stripe/price-id,jwt/secret-key,database/url}`. Los valores se leen de variables de entorno y nunca se imprimen.

El Lambda **no** recibe esos valores como variables de entorno: `backend/config.py` los lee en runtime con una sola llamada `ssm:GetParameters(WithDecryption=True)` por ambiente en el arranque frío, mapea por `Name` y exige `SecureString` no vacío. Si falta un parámetro o la lectura falla, el arranque se aborta sin caer en variables de entorno alternativas. Rotar un secreto es actualizar el parámetro: el valor nuevo se toma en el siguiente arranque frío, sin redesplegar.

La plantilla `infra/cloudformation/backend.yaml` despliega el Lambda con su rol:

```bash
aws cloudformation deploy \
  --template-file infra/cloudformation/backend.yaml \
  --stack-name tonal-tech-backend-staging \
  --parameter-overrides \
    Environment=staging \
    CodeBucket=tonal-tech-artifacts-staging \
    VideosBucketName=tonal-tech-videos-staging \
    CorsOrigins=https://www.example.com \
  --capabilities CAPABILITY_IAM
```

El rol solo permite `s3:GetObject`/`s3:PutObject` sobre el bucket de videos, `logs:CreateLogStream`/`logs:PutLogEvents` sobre su log group y `ssm:GetParameters` sobre las 5 ARN exactas de `/tonal-tech/<ambiente>/...`. No hay claves AWS estáticas: el Lambda usa el rol de ejecución. `AWS_REGION` no se declara porque es una variable reservada por Lambda.

## 8. Base de datos y pooler

El engine se construye con `build_engine(database_url, environment)` en `backend/services/persistence.py`:

| Entorno | Pool | Notas |
|---|---|---|
| SQLite `:memory:` | `StaticPool` | Solo tests unitarios |
| SQLite archivo | `QueuePool` | Permite conexiones concurrentes en tests |
| PostgreSQL `dev` | `QueuePool` por defecto | Sin límite artificial |
| PostgreSQL `staging`/`prod` | `pool_size=1`, `max_overflow=0`, `pool_pre_ping=True`, `pool_recycle=300` | Una conexión por contenedor Lambda |

`connect_timeout=5` en PostgreSQL para fallar rápido cuando la base no responde.

**Pooler obligatorio en producción.** Sin él, N invocaciones concurrentes abren N conexiones y agotan `max_connections`. Opciones, de mayor a menor costo:

1. **RDS Proxy** delante de RDS/Aurora: administra el pool y sobrevive a los cold starts.
2. **Aurora Serverless v2** con proxy integrado.
3. **Pooler externo** (Neon, Supabase, PgBouncer) mientras el volumen sea bajo.

**Migraciones.** `init_db()` no corre en el arranque. Se ejecuta como paso único:

```bash
DATABASE_URL=... python -m backend.scripts.init_db
```

Es idempotente: crea tablas faltantes, añade columnas nuevas y siembra los 3 cursos solo si no existen.

### 8.1 Base aislada por ambiente

Cada ambiente usa su propia base y su propio secreto; ninguna comparte instancia ni credencial.

| Ambiente | Base | Secreto |
|---|---|---|
| `staging` | Instancia propia, datos desechables | `/tonal-tech/staging/DATABASE_URL` |
| `prod` | Instancia propia, respaldos activos | `/tonal-tech/prod/DATABASE_URL` |

El nombre de la base y el usuario se crean con la instancia; `DATABASE_URL` se siembra con `infra/scripts/seed-parameters.sh` y el Lambda lo lee en runtime con `ssm:GetParameters`. Nunca se inyecta en el despliegue ni se versiona.

### 8.2 Conectividad

| Origen | Ruta | Requisito |
|---|---|---|
| Lambda del backend | Subredes privadas + security group propio hacia el puerto 5432 de la base | `VpcConfig` en `backend.yaml`; sin NAT no alcanza Stripe ni S3, así que se requiere NAT o VPC endpoint |
| Ejecutor de migraciones | Runner de GitHub Actions o host administrativo con acceso al puerto 5432 | Si la base es privada, el runner no llega: ejecutar la migración desde un Lambda dentro de la VPC o desde un bastión |
| Pooler | Entre el Lambda y la base | Obligatorio en `prod`; en `staging` puede omitirse si la concurrencia es baja |

**Ejecutor de migraciones autorizado.** Un único paso, antes del cambio de alias del Lambda y con la misma `DATABASE_URL` del ambiente. En el pipeline lo ejecuta el job que despliega el backend; manualmente, solo un operador con acceso al secreto. Nunca lo ejecuta el Lambda durante un request.

### 8.3 Presupuesto de conexiones

Cada contenedor Lambda abre como máximo `pool_size + max_overflow = 1` conexión. El total se calcula con la concurrencia reservada:

| Concepto | Conexiones |
|---|---|
| Lambda (`ReservedConcurrentExecutions` × 1) | 10 |
| Ejecutor de migraciones | 2 |
| Sesiones administrativas | 3 |
| **Total** | **15** |

Con `max_connections=100` en PostgreSQL quedan 85 conexiones de holgura. Si se sube la concurrencia reservada por encima de 90, el pooler deja de ser opcional y pasa a ser obligatorio también en `staging`. El test `test_connection_budget_fits_postgres_max_connections` comprueba esta aritmética contra `LAMBDA_POOL_SETTINGS`.

## 9. CI/CD con OIDC

El workflow `.github/workflows/deploy-aws.yml` despliega sin claves AWS de larga vida.

**Configurar los GitHub Environments antes de crear y activar el rol.** El rol OIDC solo acepta tokens cuyo `sub` sea exactamente `repo:<owner>/<repo>:environment:<ambiente>`, así que los environments deben existir primero (Settings → Environments):

| Environment | Ramas seleccionadas | Tags | Aprobación |
|---|---|---|---|
| `staging` | solo `main` | ninguna | no requerida |
| `prod` | solo `main` | ninguna | revisores obligatorios |

GitHub puede crear automáticamente un entorno sin protecciones. Verifica sus reglas antes de habilitar el rol. El rol no tiene parámetro de rama: la protección de rama vive en el workflow (`if: github.ref == 'refs/heads/main'` en `build-frontend` y `deploy-frontend`) y en la política de despliegue del environment, que bloquea otras ramas incluso con `workflow_dispatch`.

**Crear el rol OIDC (una vez por ambiente):**

```bash
aws cloudformation deploy \
  --template-file infra/cloudformation/oidc.yaml \
  --stack-name tonal-tech-oidc-staging \
  --parameter-overrides \
    Environment=staging \
    GitHubOwner=TonalTech-integrations \
    GitHubRepo=tonal-tech-landing \
    CreateOidcProvider=true \
    ArtifactsBucketName=tonal-tech-artifacts-staging \
    SiteBucketName=tonal-tech-landing-staging \
    LambdaFunctionName=tonal-tech-backend-staging \
    CloudFrontDistributionId=EXXXXXXXXXXXXX \
  --capabilities CAPABILITY_IAM
```

Usar `CreateOidcProvider=false` si el proveedor `token.actions.githubusercontent.com` ya existe en la cuenta.

**Variables del repositorio** (Settings → Secrets and variables → Actions → Variables), por environment:

| Variable | Uso |
|---|---|
| `AWS_DEPLOY_ROLE_ARN` | ARN del rol OIDC |
| `SITE_BUCKET` | Bucket del frontend |
| `CLOUDFRONT_DISTRIBUTION_ID` | Distribución a invalidar |
| `ARTIFACTS_BUCKET` | Bucket del zip del backend |
| `LAMBDA_FUNCTION_NAME` | Función a actualizar |
| `VIDEOS_BUCKET` | Bucket de videos |
| `API_BASE_URL` | URL de la API para el build y el smoke |
| `SITE_URL` | Origen permitido por CORS |

**Secrets** por environment: `JWT_SECRET_KEY`, `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_PRICE_ID`, `DATABASE_URL`.

**Jobs:** `backend-tests` → `frontend-checks` → `build-frontend` / `package-lambda` → `deploy-frontend` → `deploy-lambda` → `smoke`. El smoke revierte el alias `live` a la versión anterior si falla.

`deploy.yml` (GitHub Pages) se conserva como respaldo hasta que los stacks de AWS estén creados.

## 10. Observabilidad y rollback

**Alarmas.** `infra/cloudformation/observability.yaml` crea el topic `tonal-tech-alerts-<ambiente>` y cinco alarmas:

| Alarma | Métrica | Umbral |
|---|---|---|
| `lambda-errors` | `Errors` | ≥ 1 en 5 min |
| `lambda-throttles` | `Throttles` | ≥ 1 en 5 min |
| `lambda-duration-p95` | `Duration` p95 | > 5000 ms en 15 min |
| `api-5xx` | `5XXError` | ≥ 5 en 5 min |
| `api-4xx-rate` | `4XXError / Count` | > 20 % en 15 min |

```bash
aws cloudformation deploy \
  --template-file infra/cloudformation/observability.yaml \
  --stack-name tonal-tech-observability-staging \
  --parameter-overrides \
    Environment=staging \
    LambdaFunctionName=tonal-tech-backend-staging \
    ApiId=xxxxxxxxxx \
    AlertEmail=ops@example.com \
  --capabilities CAPABILITY_IAM
```

**Rollback del backend:**

```bash
LAMBDA_FUNCTION_NAME=tonal-tech-backend-staging \
API_BASE_URL=https://api.example.com \
./infra/scripts/rollback-lambda.sh
```

Sin argumento toma la versión publicada anterior; con argumento usa la indicada. Mueve el alias `live`, valida `GET /` y no borra versiones.

**Rollback del frontend:**

```bash
SITE_BUCKET=tonal-tech-landing-staging \
CLOUDFRONT_DISTRIBUTION_ID=EXXXXXXXXXXXXX \
./infra/scripts/rollback-frontend.sh <sha-anterior>
```

Restaura `releases/<sha>/` en la raíz, excluye `releases/*` del borrado e invalida `/*`.

**Registro.** Ambos scripts anexan una línea TSV a `build/rollback-log.tsv` (configurable con `ROLLBACK_LOG`) con fecha UTC, componente, versión origen, versión destino y responsable.

## 11. Notas

- El bucket es privado: el acceso directo por URL de S3 devuelve 403. Solo CloudFront lee mediante OAC.
- `NEXT_PUBLIC_BASE_PATH` vacío sirve el sitio en la raíz. Para GitHub Pages se sigue usando `/tonal-tech-landing` (ver `.github/workflows/deploy.yml`).
- La invalidación `/*` se cuenta como una sola ruta, pero tiene costo: agrupar despliegues.
- El rollback del frontend se apoya en el versionado del bucket: restaurar la versión anterior de los objetos o re-sincronizar el artefacto del commit previo.
