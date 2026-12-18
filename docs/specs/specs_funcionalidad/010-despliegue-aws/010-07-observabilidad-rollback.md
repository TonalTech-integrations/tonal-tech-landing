# 010-07 - Observabilidad, límites y rollback

- **Spec padre:** [010 - Despliegue en AWS](../../010-despliegue-aws-s3-lambda.md) (secciones: 5.3, 5.8, 8.8, 6, 7)
- **Estado:** implementada (2026-12-18) — pendiente la verificación en AWS
- **Fecha:** 2026-12-18
- **Tipo:** Infraestructura / Operación
- **Dependencias:** 010-03, 010-06
- **Suite de pruebas sugerida:** `backend/tests/test_observability.py`

## 1. Descripción

Define cómo se observa y se revierte el despliegue serverless: logs con retención, alarmas de CloudWatch, límites de concurrencia y procedimiento de rollback por componente con alias de Lambda y artefacto anterior del frontend. Complementa la operación de la spec 009 para la topología de la 010.

## 2. Requisitos cubiertos

| ID padre | Requisito | Prioridad |
|----------|-----------|-----------|
| R13 | Logs en CloudWatch con retención y alarmas de errores, throttles y duración | Media |
| R14 | Rollback por componente documentado y probado | Alta |
| R16 | Health check `GET /` tras cada despliegue | Media |

## 3. Diseño

**Logs.** Log group `/aws/lambda/tonal-tech-backend-<ambiente>` con retención de 30 días; logs de acceso de API Gateway en `/aws/apigateway/tonal-tech-<ambiente>` con retención de 14 días. Formato JSON con `requestId`, `path`, `status`, `durationMs`. Nivel INFO en producción; DEBUG prohibido.

**Alarmas (CloudWatch → SNS `tonal-tech-alerts`).**

| Alarma | Métrica | Umbral |
|--------|---------|--------|
| `lambda-errors` | `Errors` | ≥ 1 en 5 min |
| `lambda-throttles` | `Throttles` | ≥ 1 en 5 min |
| `lambda-duration-p95` | `Duration` p95 | > 5 000 ms en 15 min |
| `api-5xx` | `5XXError` | ≥ 5 en 5 min |
| `api-4xx-rate` | `4XXError` | > 20 % en 15 min (informativa) |

**Límites.** Memoria 1024 MB, timeout 29 s, `ReservedConcurrentExecutions` opcional para proteger la base; `ProvisionedConcurrency` solo si el cold start afecta la conversión.

**Rollback de Lambda.** `aws lambda update-alias --name live --function-version <N-1>`; verificar `GET /` en menos de 60 s. El rollback no toca la base: las migraciones de `init_db()` son aditivas.

**Rollback de frontend.** Re-sincronizar `releases/<sha-anterior>/` al bucket raíz e invalidar `/*`; alternativa: re-ejecutar el workflow del commit previo.

**Smoke test.** `GET /` (200 y `status: ok`), `GET /courses` (200), `POST /auth/login` con usuario de prueba (200 o 401 esperado), `OPTIONS /courses` con `Origin` del frontend (cabeceras CORS).

## 4. Especificación funcional (SDD)

- **Entrada:** despliegue completado o incidente detectado.
- **Salida:** alarmas activas, logs consultables y componente revertido a la versión anterior.
- **Reglas de negocio:**
  - Toda alarma notifica a SNS una sola vez por transición, no por cada evaluación.
  - El rollback de Lambda mueve el alias, nunca borra versiones.
  - El rollback de frontend restaura el artefacto anterior e invalida la caché.
  - Todo rollback queda registrado con fecha, versión destino y responsable.
  - Un smoke test fallido tras el despliegue dispara rollback automático.
- **Casos borde:** alarma durante el despliegue (se evalúa contra la versión nueva); versión anterior eliminada (se republica desde el sha); invalidación en curso (esperar `InProgress=false`); SNS sin suscriptores (la alarma queda en estado `ALARM` visible en consola).

## 5. Criterios de aceptación

- [x] El log group del Lambda existe con retención de 30 días.
- [x] Existen alarmas de errores, throttles, duración y 5XX con acción SNS.
- [x] El alias `live` permite mover la versión sin redesplegar código.
- [x] El rollback de Lambda restaura la versión anterior y el health check responde 200.
- [x] El rollback de frontend restaura el artefacto anterior e invalida la caché.
- [x] El smoke test cubre health check, catálogo, login y preflight CORS.
- [x] Todo rollback queda registrado.

Verificado el 2026-12-18 con 21 casos en `backend/tests/test_observability.py`. La creación del topic y las alarmas en AWS queda pendiente de desplegar el stack.

## 6. Casos de prueba (TDD Vanilla)

- `test_log_group_has_retention`: Arrange: log group del Lambda. Act: consultar retención. Assert: 30 días.
- `test_alarm_exists_for_lambda_errors`: Arrange: stack desplegado. Act: consultar alarmas. Assert: alarma sobre `Errors` con acción SNS.
- `test_alarm_exists_for_throttles`: Arrange: stack desplegado. Act: consultar alarmas. Assert: alarma sobre `Throttles`.
- `test_alarm_notifies_once_per_transition`: Arrange: alarma en estado `ALARM`. Act: dos evaluaciones fallidas. Assert: una sola notificación.
- `test_rollback_alias_points_to_previous_version`: Arrange: versión N con fallo. Act: rollback. Assert: alias en N-1 y health check 200.
- `test_rollback_does_not_delete_versions`: Arrange: rollback ejecutado. Act: listar versiones. Assert: N y N-1 siguen existiendo.
- `test_rollback_frontend_restores_previous_index`: Arrange: artefacto anterior disponible. Act: rollback. Assert: `index.html` corresponde al sha anterior.
- `test_smoke_test_hits_health_endpoint`: Arrange: despliegue completado. Act: smoke. Assert: 200 en menos de 60 s.
- `test_smoke_test_covers_cors_preflight`: Arrange: smoke. Act: `OPTIONS /courses`. Assert: cabeceras CORS presentes.
- `test_rollback_is_registered`: Arrange: rollback ejecutado. Act: consultar registro. Assert: entrada con fecha, versión y responsable.

## 6.1 Artefactos implementados (2026-12-18)

| Archivo | Contenido |
|---------|-----------|
| `infra/cloudformation/observability.yaml` | Topic SNS, suscripción opcional y 5 alarmas (errores, throttles, p95, 5XX, tasa 4XX con métrica matemática) |
| `infra/scripts/rollback-lambda.sh` | Mueve el alias `live`, valida `GET /` y registra el rollback |
| `infra/scripts/rollback-frontend.sh` | Restaura `releases/<sha>/`, invalida CloudFront y registra el rollback |
| `.github/workflows/deploy-aws.yml` | Smoke ampliado: health con cuerpo, catálogo, login y preflight CORS |
| `backend/tests/test_observability.py` | 21 casos sobre plantilla, scripts y smoke |

## 7. Riesgos y consideraciones

- **Alarmas ruidosas:** umbrales demasiado bajos generan fatiga; ajustar tras dos semanas de operación.
- **Costo de logs:** retención larga y nivel DEBUG incrementan el costo; mantener INFO y 30 días.
- **Rollback de base de datos:** no está cubierto aquí; restaurar un backup exige ventana acordada (009 §5.8).
- **Concurrencia reservada:** proteger la base puede provocar throttles visibles al usuario; monitorear `Throttles` antes de fijarla.
