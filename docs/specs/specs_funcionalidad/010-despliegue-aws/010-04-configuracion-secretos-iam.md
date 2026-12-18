# 010-04 - Configuración, secretos y rol IAM

- **Spec padre:** [010 - Despliegue en AWS](../../010-despliegue-aws-s3-lambda.md) (secciones: 5.5, 5.9, 8.5, 6, 7)
- **Estado:** implementada (2026-12-18) — pendiente la verificación en AWS
- **Fecha:** 2026-12-18
- **Tipo:** Backend / Infraestructura
- **Dependencias:** 010-02
- **Suite de pruebas sugerida:** `backend/tests/test_settings_lambda.py`

## 1. Descripción

Adapta `backend/config.py` y `backend/services/storage.py` al modelo de credenciales de Lambda: sin claves AWS estáticas, con secretos inyectados desde SSM Parameter Store o Secrets Manager y con validación de arranque que impide `PAYMENTS_MOCK=true` en producción.

## 2. Requisitos cubiertos

| ID padre | Requisito | Prioridad |
|----------|-----------|-----------|
| R8 | Configuración por variables de entorno; secretos en SSM/Secrets Manager, nunca en el zip ni en el repositorio | Alta |
| R9 | Rol IAM de ejecución para S3, sin `AWS_ACCESS_KEY_ID` ni `AWS_SECRET_ACCESS_KEY` estáticas | Alta |
| R15 | `PAYMENTS_MOCK=false` obligatorio en producción | Alta |

## 3. Diseño

**`backend/config.py`.** Hoy `aws_access_key_id` y `aws_secret_access_key` son `Field(...)` obligatorios. Pasan a `Optional[str] = Field(None, env=...)`. El resto se mantiene: `stripe_secret_key`, `stripe_webhook_secret`, `stripe_price_id`, `aws_s3_bucket`, `jwt_secret_key` obligatorios; `aws_region`, `cors_origins`, `database_url`, `app_url`, `payments_mock`, `jwt_algorithm`, `access_token_expire_minutes` con default.

**`backend/services/storage.py`.** Hoy construye el cliente con credenciales explícitas:

```python
s3_client = boto3.client(
    "s3",
    aws_access_key_id=settings.aws_access_key_id,
    aws_secret_access_key=settings.aws_secret_access_key,
    region_name=settings.aws_region,
)
```

Pasa a incluir las claves solo cuando existen, dejando que `boto3` use la cadena de credenciales por defecto (rol del Lambda en AWS, perfil local en dev).

**Secretos.** SSM Parameter Store `SecureString` por ambiente:

| Parámetro | Contenido |
|-----------|-----------|
| `/tonal-tech/<ambiente>/stripe/secret-key` | `STRIPE_SECRET_KEY` |
| `/tonal-tech/<ambiente>/stripe/webhook-secret` | `STRIPE_WEBHOOK_SECRET` |
| `/tonal-tech/<ambiente>/stripe/price-id` | `STRIPE_PRICE_ID` |
| `/tonal-tech/<ambiente>/jwt/secret-key` | `JWT_SECRET_KEY` |
| `/tonal-tech/<ambiente>/database/url` | `DATABASE_URL` |

El pipeline lee los parámetros y los pasa como variables de entorno del Lambda en el despliegue; no se escriben en el repositorio ni en el zip.

**Rol IAM de ejecución.** Permisos mínimos:

- `s3:PutObject`, `s3:GetObject` sobre `arn:aws:s3:::<bucket-videos>/*`.
- `logs:CreateLogStream`, `logs:PutLogEvents` sobre el log group del Lambda.
- `ssm:GetParameter`/`ssm:GetParameters` sobre `/tonal-tech/<ambiente>/*` (solo si se leen en runtime).
- Sin `s3:*` sobre `*`, sin `iam:*`, sin claves de larga vida.

**Validación de arranque.** Si `PAYMENTS_MOCK=true` y el ambiente es `prod`, `Settings` lanza error explícito y la app no arranca (coherente con 009 §8.1).

## 4. Especificación funcional (SDD)

- **Entrada:** variables de entorno del Lambda + parámetros de SSM/Secrets Manager.
- **Salida:** `Settings` válidas al primer uso y cliente S3 construido con la cadena de credenciales por defecto.
- **Reglas de negocio:**
  - Las claves AWS estáticas son opcionales; si están presentes, se usan (dev local).
  - Si faltan, `boto3` resuelve el rol del Lambda sin error.
  - `PAYMENTS_MOCK=false` obligatorio en prod.
  - `JWT_SECRET_KEY` obligatoria y sin default.
  - Un error de configuración nombra la variable faltante.
- **Casos borde:** variable presente pero vacía (se trata como ausente); secreto rotado sin redeploy (se relee en el siguiente cold start); `CORS_ORIGINS` con espacios o comas extra (se normaliza con `get_cors_origins`).

## 5. Criterios de aceptación

- [x] `Settings` se instancia sin `AWS_ACCESS_KEY_ID` ni `AWS_SECRET_ACCESS_KEY`.
- [x] El cliente S3 no recibe credenciales explícitas cuando las claves están ausentes.
- [x] `PAYMENTS_MOCK=true` con ambiente `prod` impide el arranque.
- [x] El error de una variable faltante menciona su nombre.
- [x] Ningún secreto aparece en el zip, en el repositorio ni en los logs del pipeline.
- [x] El rol IAM solo permite S3 del bucket de videos y escritura de logs.

Verificado el 2026-12-18 con 18 casos en `backend/tests/test_settings_lambda.py`. La comprobación del rol contra una cuenta AWS queda pendiente de crear el stack.

## 6. Casos de prueba (TDD Vanilla)

- `test_settings_allow_absent_static_aws_keys`: Arrange: entorno sin claves AWS. Act: instanciar `Settings`. Assert: sin error y campos `None`.
- `test_settings_use_static_keys_when_present`: Arrange: claves definidas. Act: instanciar. Assert: se conservan los valores.
- `test_storage_uses_default_credential_chain_when_keys_absent`: Arrange: settings sin claves. Act: construir el cliente. Assert: no se pasan credenciales explícitas.
- `test_storage_passes_explicit_keys_when_present`: Arrange: settings con claves. Act: construir el cliente. Assert: se pasan al constructor.
- `test_prod_rejects_payments_mock_true`: Arrange: ambiente prod con `PAYMENTS_MOCK=true`. Act: validar arranque. Assert: error explícito.
- `test_missing_required_env_var_names_it_in_error`: Arrange: entorno sin `AWS_S3_BUCKET`. Act: instanciar. Assert: el mensaje menciona `AWS_S3_BUCKET`.
- `test_empty_env_var_treated_as_missing`: Arrange: `JWT_SECRET_KEY=""`. Act: instanciar. Assert: error de validación.
- `test_lambda_env_has_no_secret_values`: Arrange: configuración del Lambda. Act: inspeccionar variables. Assert: solo nombres y referencias, sin valores de Stripe ni JWT.
- `test_iam_role_has_no_wildcard_s3`: Arrange: política del rol. Act: inspeccionar acciones y recursos. Assert: sin `s3:*` sobre `*`.

## 6.1 Artefactos implementados (2026-12-18)

| Archivo | Contenido |
|---------|-----------|
| `backend/config.py` | Claves AWS opcionales, campo `environment` y validación de arranque con nombres de variable |
| `backend/services/storage.py` | `build_s3_client()` que omite credenciales explícitas cuando no existen |
| `infra/cloudformation/backend.yaml` | Lambda arm64 con rol de mínimo privilegio, log group de 30 días y secretos por referencia dinámica |
| `infra/scripts/seed-parameters.sh` | Crea los `SecureString` en SSM sin imprimir valores |
| `backend/tests/test_settings_lambda.py` | 18 casos: 12 de configuración y almacenamiento, 6 sobre la plantilla |

## 7. Riesgos y consideraciones

- **Secretos en variables de entorno:** visibles para quien pueda leer la configuración del Lambda; se mitiga con permisos IAM acotados y rotación.
- **Rotación:** cambiar un secreto exige actualizar el parámetro y redesplegar o forzar cold start; documentar en el runbook.
- **Historial de git:** si un `.env` se comiteó alguna vez, rotar los valores aunque el archivo ya no esté.
- **Permisos amplios:** el rol del Lambda es el límite real de daño; revisarlo en cada iteración.
