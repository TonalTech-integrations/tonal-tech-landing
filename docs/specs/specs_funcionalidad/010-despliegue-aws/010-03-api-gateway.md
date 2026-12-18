# 010-03 - API Gateway HTTP API y ruteo

- **Spec padre:** [010 - Despliegue en AWS](../../010-despliegue-aws-s3-lambda.md) (secciones: 5.4, 5.9, 8.4, 6, 7)
- **Estado:** implementada (2026-12-18) — pendiente la verificación en AWS
- **Fecha:** 2026-12-18
- **Tipo:** Infraestructura
- **Dependencias:** 010-02 (handler del Lambda)
- **Suite de pruebas sugerida:** `backend/tests/test_api_gateway_template.py`

## 1. Descripción

Expone el Lambda por una HTTP API de API Gateway con una única ruta `$default` e integración proxy, de modo que todos los endpoints actuales y futuros lleguen al backend sin declarar rutas individuales. Resuelve CORS en una sola capa y fija límites compatibles con el timeout del Lambda.

## 2. Requisitos cubiertos

| ID padre | Requisito | Prioridad |
|----------|-----------|-----------|
| R6 | HTTP API con ruta `$default`, integración proxy y payload 2.0 | Alta |
| R7 | CORS en una sola capa y preflight `OPTIONS` que llega al Lambda | Alta |
| R16 | `GET /` responde 200 a través de API Gateway | Media |

## 3. Diseño

**API.** Tipo HTTP API (no REST API): menor costo, menor latencia y configuración más simple para proxy Lambda.

**Ruta.** `$default` con integración `AWS_PROXY`, que cubre `/`, `/auth/*`, `/courses/*`, `/lessons/*`, `/payments/*`, `/videos/*`, `/leads/*` y `/admin/*`. No se declaran rutas por endpoint: cualquier ruta nueva del backend funciona sin tocar infraestructura.

**Payload.** `PayloadFormatVersion: "2.0"`; Mangum lee `requestContext.http.method` y `rawPath`.

**CORS.** `CorsConfiguration` desactivada en el gateway. `CORSMiddleware` de FastAPI (`backend/main.py`) emite las cabeceras con `CORS_ORIGINS`. Duplicar CORS produce cabeceras repetidas y el navegador rechaza la respuesta.

**Stage.** `$default` con `AutoDeploy: true`; throttling por defecto (10 000 rps de ráfaga, 5 000 rps sostenidos) y límite de integración de 29 s.

**Dominio.** `api.<dominio>` con certificado ACM en la misma región de la API y registro DNS alias (`A`/`AAAA`).

**Logs de acceso.** Formato JSON con `requestId`, `status`, `path`, `integrationErrorMessage`; destino en CloudWatch (010-07).

## 4. Especificación funcional (SDD)

- **Entrada:** cualquier método HTTP y cualquier ruta.
- **Salida:** invocación del Lambda con el path original y la respuesta tal cual la produce FastAPI.
- **Reglas de negocio:**
  - `$default` cubre todos los métodos y rutas; no se declaran rutas individuales.
  - El path llega sin prefijo de stage (`rawPath` conserva `/courses/...`).
  - El preflight `OPTIONS` se enruta al Lambda y FastAPI responde 200 con las cabeceras CORS.
  - El timeout de integración es 29 s, menor al máximo de 30 s de API Gateway.
  - Un error del Lambda se propaga como 502 con `integrationErrorMessage` en los logs de acceso.
- **Casos borde:** ruta con varios segmentos (`/admin/leads/12`); método no usado (`DELETE /courses`) que responde 405 desde FastAPI; `OPTIONS` sin `Origin`; path con `trailingSlash`; query string con parámetros repetidos.

## 5. Criterios de aceptación

- [x] Existe la ruta `$default` con integración `AWS_PROXY` y payload 2.0.
- [x] `GET /` a través de la API devuelve 200 con el cuerpo del health check.
- [x] `GET /courses`, `POST /auth/login` y `GET /admin/leads` llegan al Lambda con su path completo.
- [x] El preflight `OPTIONS` devuelve `Access-Control-Allow-Origin` con el origen del frontend.
- [x] El gateway no emite cabeceras CORS duplicadas.
- [x] El timeout de integración es de 29 s.
- [x] El stage `$default` tiene auto-deploy activo.

Verificado el 2026-12-18: la plantilla se valida con 14 casos en `backend/tests/test_api_gateway_template.py` y el handler se invoca en local con eventos payload 2.0. La comprobación contra una API desplegada queda pendiente de crear el stack en AWS.

## 6. Casos de prueba (TDD Vanilla)

- `test_default_route_catches_root_path`: Arrange: `GET /`. Act: invocar por la API. Assert: 200 y `status: ok`.
- `test_default_route_catches_nested_path`: Arrange: `GET /admin/leads/12`. Act: invocar. Assert: llega al Lambda con el path completo.
- `test_default_route_catches_all_methods`: Arrange: `POST`, `PUT`, `PATCH`, `DELETE` sobre rutas existentes. Act: invocar. Assert: ninguna devuelve 403 de gateway.
- `test_payload_format_is_2_0`: Arrange: integración configurada. Act: inspeccionar. Assert: `PayloadFormatVersion == "2.0"`.
- `test_gateway_cors_not_duplicated`: Arrange: petición con `Origin`. Act: inspeccionar cabeceras. Assert: una sola `Access-Control-Allow-Origin`.
- `test_preflight_options_returns_cors_headers`: Arrange: `OPTIONS /courses` con `Origin` del frontend. Act: invocar. Assert: cabeceras CORS presentes y 200.
- `test_integration_timeout_is_29s_or_less`: Arrange: integración configurada. Act: inspeccionar. Assert: timeout ≤ 29 s.
- `test_stage_auto_deploys`: Arrange: stage `$default`. Act: inspeccionar. Assert: `AutoDeploy == true`.
- `test_unknown_method_returns_405_from_backend`: Arrange: `DELETE /courses`. Act: invocar. Assert: 405 emitido por FastAPI, no por el gateway.

## 6.1 Artefactos implementados (2026-12-18)

| Archivo | Contenido |
|---------|-----------|
| `infra/cloudformation/api.yaml` | HTTP API, integración `AWS_PROXY` 2.0, ruta `$default`, stage con auto-deploy, permiso acotado, log group y dominio opcional |
| `infra/scripts/deploy-api.sh` | Resuelve el ARN del Lambda, despliega el stack y ejecuta smoke test de `GET /` |
| `backend/tests/test_api_gateway_template.py` | 14 casos: 11 estructurales sobre la plantilla y 3 de invocación real del handler |

## 7. Riesgos y consideraciones

- **Timeout de 30 s:** cualquier operación síncrona debe caber en 29 s; las tareas largas se mueven a procesos asíncronos.
- **CORS duplicado:** es el error más común al migrar; se resuelve dejando CORS solo en FastAPI.
- **Costo por request:** API Gateway cobra por millón de peticiones; el tráfico de la landing es bajo, pero el webhook de Stripe y los sondeos de salud suman.
- **Rutas futuras:** al no declarar rutas, un endpoint nuevo queda expuesto automáticamente; la autorización debe vivir en el backend, no en el gateway.
