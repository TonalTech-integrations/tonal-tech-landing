# 010-04 - Configuración, secretos y rol IAM

- **Spec padre:** [010 - Despliegue en AWS](../../010-despliegue-aws-s3-lambda.md) (secciones: 5.5, 5.9, 8.5, 6, 7)
- **Estado:** implementada (2026-12-18) — pendiente la verificación en AWS
- **Fecha:** 2026-12-18
- **Tipo:** Backend / Infraestructura
- **Dependencias:** 010-02
- **Suite de pruebas sugerida:** `backend/tests/test_settings_lambda.py`

## 1. Descripción

Adapta `backend/config.py` y `backend/services/storage.py` al modelo de credenciales de Lambda: sin claves AWS estáticas, con los 5 secretos leídos en runtime desde SSM Parameter Store como `SecureString` en el arranque frío y con validación de arranque que impide `PAYMENTS_MOCK=true` en producción.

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

El pipeline **no** inyecta estos valores: no aparecen en el repositorio, ni en el zip, ni en la configuración del Lambda. Se leen en runtime.

**Lectura en runtime.** `get_settings()` solo consulta SSM cuando corre en Lambda (`AWS_LAMBDA_FUNCTION_NAME` presente) y exige `ENVIRONMENT` en `staging` o `prod`. El helper `_load_ssm_parameters(environment)` está decorado con `functools.cache`, de modo que hay una única llamada `ssm:GetParameters(Names=..., WithDecryption=True)` por ambiente y arranque frío:

- Los 5 paths se resuelven desde `SSM_PARAMETER_PATHS` y se mapean por `Name`, nunca por el orden de la respuesta.
- Cada parámetro debe existir, tener `Type == "SecureString"` y `Value` no vacío; si no, se lanza `RuntimeError` nombrando el path.
- Falla cerrado: un error de SSM no cae en variables de entorno alternativas, y el mensaje no incluye valores ni el texto del SDK.
- Los valores se pasan como kwargs en minúsculas al constructor de `Settings`, sin tocar `os.environ`.
- Un `ValidationError` de Pydantic se resume en `RuntimeError` usando solo los mensajes, sin las entradas de validación.
- En dev no se llama a SSM: se mantiene `.env` y la cadena de credenciales local.

**Rol IAM de ejecución.** Permisos mínimos:

- `s3:PutObject`, `s3:GetObject` sobre `arn:aws:s3:::<bucket-videos>/*`.
- `logs:CreateLogStream`, `logs:PutLogEvents` sobre el log group del Lambda.
- `ssm:GetParameters` sobre las 5 ARN exactas de `/tonal-tech/<ambiente>/...` que se leen en runtime; sin comodín sobre el prefijo.
- Sin `s3:*` sobre `*`, sin `iam:*`, sin claves de larga vida.

**Validación de arranque.** Si `PAYMENTS_MOCK=true` y el ambiente es `prod`, `Settings` lanza error explícito y la app no arranca (coherente con 009 §8.1).

## 4. Especificación funcional (SDD)

- **Entrada:** variables de entorno del Lambda + una lectura `ssm:GetParameters` de los 5 `SecureString` del ambiente.
- **Salida:** `Settings` válidas al primer uso y cliente S3 construido con la cadena de credenciales por defecto.
- **Reglas de negocio:**
  - Las claves AWS estáticas son opcionales; si están presentes, se usan (dev local).
  - Si faltan, `boto3` resuelve el rol del Lambda sin error.
  - Los secretos se leen una sola vez por ambiente y arranque frío; el mapeo es por `Name`.
  - `PAYMENTS_MOCK=false` obligatorio en prod.
  - `JWT_SECRET_KEY` obligatoria y sin default.
  - Un error de configuración nombra la variable o el parámetro faltante, sin valores ni errores del SDK.
- **Casos borde:** variable presente pero vacía (se trata como ausente); parámetro ausente, vacío o que no sea `SecureString` (arranque abortado); respuesta de SSM en orden distinto al solicitado; secreto rotado sin redeploy (se relee en el siguiente cold start); `CORS_ORIGINS` con espacios o comas extra (se normaliza con `get_cors_origins`).

## 5. Criterios de aceptación

- [x] `Settings` se instancia sin `AWS_ACCESS_KEY_ID` ni `AWS_SECRET_ACCESS_KEY`.
- [x] El cliente S3 no recibe credenciales explícitas cuando las claves están ausentes.
- [x] Los 5 `SecureString` se leen con una sola llamada `ssm:GetParameters` por ambiente en el arranque frío.
- [x] El mapeo es por `Name` y falla si el parámetro falta, está vacío o no es `SecureString`.
- [x] El arranque falla cerrado sin caer en variables de entorno alternativas y sin exponer valores ni errores del SDK.
- [x] El despliegue no inyecta secretos ni declara `AWS_REGION`.
- [x] `PAYMENTS_MOCK=true` con ambiente `prod` impide el arranque.
- [x] El error de una variable faltante menciona su nombre.
- [x] Ningún secreto aparece en el zip, en el repositorio ni en los logs del pipeline.
- [x] El rol IAM solo permite S3 del bucket de videos, escritura de logs y `ssm:GetParameters` sobre las 5 ARN exactas.

Verificado el 2026-12-18 con 31 casos en `backend/tests/test_settings_lambda.py`. La comprobación del rol contra una cuenta AWS queda pendiente de crear el stack.

## 6. Casos de prueba (TDD Vanilla)

- `test_settings_allow_absent_static_aws_keys`: Arrange: entorno sin claves AWS. Act: instanciar `Settings`. Assert: sin error y campos `None`.
- `test_settings_use_static_keys_when_present`: Arrange: claves definidas. Act: instanciar. Assert: se conservan los valores.
- `test_storage_uses_default_credential_chain_when_keys_absent`: Arrange: settings sin claves. Act: construir el cliente. Assert: no se pasan credenciales explícitas.
- `test_storage_passes_explicit_keys_when_present`: Arrange: settings con claves. Act: construir el cliente. Assert: se pasan al constructor.
- `test_prod_rejects_payments_mock_true`: Arrange: ambiente prod con `PAYMENTS_MOCK=true`. Act: validar arranque. Assert: error explícito.
- `test_missing_required_env_var_names_it_in_error`: Arrange: entorno sin `AWS_S3_BUCKET`. Act: instanciar. Assert: el mensaje menciona `AWS_S3_BUCKET`.
- `test_empty_env_var_treated_as_missing`: Arrange: `JWT_SECRET_KEY=""`. Act: instanciar. Assert: error de validación.
- `test_lambda_env_has_no_secret_values`: Arrange: configuración del Lambda. Act: inspeccionar variables. Assert: solo nombres y referencias, sin valores de Stripe ni JWT.
- `test_lambda_env_has_no_reserved_aws_region`: Arrange: configuración del Lambda. Act: inspeccionar variables. Assert: `AWS_REGION` no se declara.
- `test_lambda_reads_five_secure_strings_once`: Arrange: SSM simulado. Act: `get_settings()` dos veces. Assert: una sola llamada con `WithDecryption=True` y los 5 nombres.
- `test_lambda_maps_parameters_by_name_not_order`: Arrange: respuesta de SSM en orden inverso. Act: `get_settings()`. Assert: cada campo recibe su valor.
- `test_lambda_cache_is_per_environment`: Arrange: dos ambientes. Act: `get_settings()` en cada uno. Assert: una llamada por ambiente.
- `test_lambda_rejects_missing_parameter`: Arrange: respuesta sin un parámetro. Act: `get_settings()`. Assert: error que nombra el path.
- `test_lambda_rejects_non_secure_string`: Arrange: parámetro `String`. Act: `get_settings()`. Assert: error que nombra el path y no el valor.
- `test_lambda_rejects_empty_parameter_value`: Arrange: parámetro con espacios. Act: `get_settings()`. Assert: error que nombra el path.
- `test_lambda_fails_closed_even_with_env_fallback`: Arrange: SSM vacío y variable de entorno con valor. Act: `get_settings()`. Assert: error, sin usar el respaldo.
- `test_lambda_sdk_error_does_not_leak_values`: Arrange: el SDK lanza excepción con datos. Act: `get_settings()`. Assert: el mensaje no repite el error ni los valores.
- `test_lambda_requires_staging_or_prod_environment`: Arrange: `ENVIRONMENT=dev` en Lambda. Act: `get_settings()`. Assert: error que nombra `ENVIRONMENT` y ninguna llamada a SSM.
- `test_lambda_does_not_modify_os_environ`: Arrange: entorno capturado. Act: `get_settings()`. Assert: `os.environ` intacto.
- `test_lambda_validation_error_hides_pydantic_inputs`: Arrange: valor no numérico en una variable. Act: `get_settings()`. Assert: el mensaje no incluye `input_value` ni el valor.
- `test_local_settings_do_not_call_ssm`: Arrange: sin `AWS_LAMBDA_FUNCTION_NAME`. Act: `get_settings()`. Assert: sin llamadas a SSM y `.env` vigente.
- `test_iam_role_has_no_wildcard_s3`: Arrange: política del rol. Act: inspeccionar acciones y recursos. Assert: sin `s3:*` sobre `*`.
- `test_iam_role_scopes_logs_and_ssm`: Arrange: política del rol. Act: inspeccionar acciones y recursos. Assert: solo `ssm:GetParameters` sobre las 5 ARN exactas.

## 6.1 Artefactos implementados (2026-12-18)

| Archivo | Contenido |
|---------|-----------|
| `backend/config.py` | Claves AWS opcionales, campo `environment`, lectura cacheada de los 5 `SecureString` por ambiente y validación de arranque con nombres de variable |
| `backend/services/storage.py` | `build_s3_client()` que omite credenciales explícitas cuando no existen |
| `infra/cloudformation/backend.yaml` | Lambda arm64 con rol de mínimo privilegio, log group de 30 días, sin secretos inyectados y `ssm:GetParameters` sobre las 5 ARN exactas |
| `infra/scripts/seed-parameters.sh` | Crea los `SecureString` en SSM sin imprimir valores |
| `backend/tests/test_settings_lambda.py` | 31 casos de configuración, almacenamiento, lectura de SSM y validación de la plantilla |

## 7. Riesgos y consideraciones

- **Secretos fuera de las variables de entorno:** no se inyectan en el despliegue; se leen de SSM en el arranque frío y solo viven en memoria del proceso. Se mitiga con permisos IAM acotados a las 5 ARN.
- **Rotación:** actualizar el parámetro basta; el valor nuevo se toma en el siguiente arranque frío, sin redesplegar. Documentar en el runbook.
- **Historial de git:** si un `.env` se comiteó alguna vez, rotar los valores aunque el archivo ya no esté.
- **Permisos amplios:** el rol del Lambda es el límite real de daño; revisarlo en cada iteración.
