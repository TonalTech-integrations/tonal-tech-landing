# 010-01 - Frontend estático en S3 + CloudFront

- **Spec padre:** [010 - Despliegue en AWS](../../010-despliegue-aws-s3-lambda.md) (secciones: 5.2, 5.9, 8.1, 8.2, 6, 7)
- **Estado:** implementada (2026-12-18) — pendiente la verificación en AWS
- **Fecha:** 2026-12-18
- **Tipo:** Frontend / Infraestructura
- **Dependencias:** Ninguna (primera sub-spec de la 010)
- **Suite de pruebas sugerida:** `next.config.test.ts` + verificación de despliegue en CI

## 1. Descripción

Publica la landing ya exportada (`output: "export"`, carpeta `out/`) en un bucket S3 privado servido por CloudFront con HTTPS, eliminando el `basePath` fijo `/tonal-tech-landing` que hoy impone `next.config.mjs` para GitHub Pages. Es la Fase A de la spec 010: deja el sitio accesible en un dominio propio antes de tocar el backend.

## 2. Requisitos cubiertos

| ID padre | Requisito | Prioridad |
|----------|-----------|-----------|
| R1 | Landing en S3 + CloudFront con HTTPS y sin prefijo `/tonal-tech-landing` | Alta |
| R2 | `basePath`/`assetPrefix` desde `NEXT_PUBLIC_BASE_PATH`, vacío por defecto, manteniendo `output: "export"` | Alta |
| R3 | Bucket privado, acceso solo por CloudFront con OAC | Alta |
| R4 | Reescritura de `trailingSlash` a `index.html` y 404 personalizado | Alta |

## 3. Diseño

**Configuración de Next (`next.config.mjs`).** Hoy:

```js
const basePath = '/tonal-tech-landing'
```

Pasa a:

```js
const basePath = process.env.NEXT_PUBLIC_BASE_PATH ?? ''
```

`basePath`, `assetPrefix` y `env.NEXT_PUBLIC_BASE_PATH` usan esa constante. Se conservan `output: 'export'`, `trailingSlash: true` e `images.unoptimized: true`. Los componentes ya leen `process.env.NEXT_PUBLIC_BASE_PATH` con `?? ""` (`components/site-header.tsx:28`, `components/academy-section.tsx:10`, `components/course-detail.tsx:19`, `components/academy/academy-page.tsx:103,250`, `components/academy/course-viewer.tsx:127`), por lo que con cadena vacía las rutas de imágenes quedan en la raíz.

**Bucket S3.** Nombre `tonal-tech-landing-<ambiente>`, región `us-east-1`, bloqueo de acceso público en las cuatro opciones, versionado activado (permite rollback por versión de objeto), cifrado SSE-S3.

**CloudFront.** Origen S3 con OAC y política `s3:GetObject` restringida a la distribución; `DefaultRootObject=index.html`; `ViewerProtocolPolicy=redirect-to-https`; compresión activada; certificado ACM en `us-east-1`; `AlternateDomainNames` con el dominio del ambiente.

**CloudFront Function (`viewer-request`).** Reescribe URIs terminadas en `/` a `<uri>index.html` y deja intactas las que tienen extensión. Sin esta función el origen S3 REST no resuelve index documents por prefijo.

**Respuestas de error.** 403 y 404 → `/404.html` con código 404 y `TTL=0`.

**Caché.** `_next/static/*` → `public, max-age=31536000, immutable`; `*.html`, `*.txt`, `*.json` → `public, max-age=0, must-revalidate`.

**Sincronización.** `aws s3 sync out/ s3://<bucket> --delete` con dos pasadas de metadatos (una para estáticos inmutables, otra para el resto) e invalidación `/*` al final.

## 4. Especificación funcional (SDD)

- **Entrada:** `NEXT_PUBLIC_BASE_PATH` (vacío o `/prefijo`), `NEXT_PUBLIC_API_BASE_URL`, `out/` generado por `pnpm run build`.
- **Salida:** objetos en S3, distribución CloudFront desplegada, sitio servido por HTTPS.
- **Reglas de negocio:**
  - Con `NEXT_PUBLIC_BASE_PATH` vacío, ningún HTML, CSS ni enlace contiene `/tonal-tech-landing`.
  - `trailingSlash` se mantiene: `/academy/` se sirve desde `academy/index.html`.
  - El bucket nunca es público; el sitio solo responde por CloudFront.
  - Un fallo en `s3 sync` detiene el despliegue y no invalida la caché.
- **Casos borde:** variable con `/` final (se normaliza sin barra final); build sin `NEXT_PUBLIC_API_BASE_URL` (cae a `http://localhost:8000`, solo aceptable en dev); ruta inexistente (404 personalizado); distribución en estado `InProgress` (esperar antes de invalidar).

## 5. Criterios de aceptación

- [x] `next.config.mjs` usa `process.env.NEXT_PUBLIC_BASE_PATH ?? ''` para `basePath` y `assetPrefix`.
- [x] `pnpm run build` genera `out/index.html`, `out/404.html`, `out/academy/index.html` y `out/success/index.html`.
- [x] El build con basePath vacío no contiene la cadena `/tonal-tech-landing`.
- [ ] El bucket tiene las cuatro opciones de bloqueo público activas.
- [ ] CloudFront sirve `/academy/` y `/success/` con 200.
- [ ] Una ruta inexistente devuelve `404.html` con código 404.
- [ ] Los objetos de `_next/static/` responden con `Cache-Control` inmutable.

Los cuatro criterios de infraestructura se verifican tras desplegar `infra/cloudformation/frontend.yaml`; el código y la plantilla están listos, pero el stack no se ha creado en ninguna cuenta AWS.

## 6. Casos de prueba (TDD Vanilla)

- `test_next_config_uses_env_base_path`: Arrange: `NEXT_PUBLIC_BASE_PATH` sin definir. Act: cargar `next.config.mjs`. Assert: `basePath === ''` y `assetPrefix === ''`.
- `test_next_config_accepts_custom_base_path`: Arrange: `NEXT_PUBLIC_BASE_PATH=/prefijo`. Act: cargar la configuración. Assert: `basePath === '/prefijo'`.
- `test_next_config_keeps_static_export`: Arrange: configuración cargada. Act: leer `output`. Assert: `'export'`.
- `test_static_export_contains_index_and_404`: Arrange: `pnpm run build`. Act: listar `out/`. Assert: existen `index.html` y `404.html`.
- `test_static_export_has_no_legacy_base_path`: Arrange: build con basePath vacío. Act: grep `/tonal-tech-landing` en `out/`. Assert: cero coincidencias.
- `test_static_export_points_to_configured_api_url`: Arrange: `NEXT_PUBLIC_API_BASE_URL=https://api.example.com`. Act: inspeccionar el bundle. Assert: la URL aparece y no hay `localhost:8000`.
- `test_cloudfront_function_rewrites_trailing_slash`: Arrange: URI `/academy/`. Act: ejecutar la función. Assert: `/academy/index.html`.
- `test_cloudfront_function_keeps_asset_paths`: Arrange: URI `/_next/static/chunk.js`. Act: ejecutar la función. Assert: sin cambios.
- `test_s3_sync_sets_immutable_cache_for_static_assets`: Arrange: despliegue completado. Act: leer `Cache-Control` de `_next/static/*`. Assert: contiene `immutable` y `max-age=31536000`.
- `test_s3_bucket_blocks_public_access`: Arrange: bucket configurado. Act: consultar configuración. Assert: las cuatro opciones activas.
- `test_cloudfront_serves_404_page_for_unknown_route`: Arrange: ruta `/no-existe/`. Act: petición HTTPS. Assert: 404 con el contenido de `404.html`.

## 6.1 Artefactos implementados (2026-12-18)

| Archivo | Contenido |
|---------|-----------|
| `next.config.mjs` | `basePath`/`assetPrefix` desde `NEXT_PUBLIC_BASE_PATH`, normalizado sin barra final |
| `next.config.test.ts` | 4 casos: basePath vacío, basePath propio, normalización y export estático |
| `infra/cloudformation/frontend.yaml` | Bucket privado, OAC, función de reescritura, distribución, política y salidas |
| `infra/cloudfront/rewrite-index.js` | Copia legible de la función `viewer-request` |
| `infra/scripts/deploy-frontend.sh` | Build + `s3 sync` en dos pasadas + invalidación `/*` |
| `infra/README.md` | Procedimiento de creación del stack, despliegue y verificación |
| `.github/workflows/deploy.yml` | El job de Pages pasa `NEXT_PUBLIC_BASE_PATH=/tonal-tech-landing` |
| `.gitignore` | `out/` deja de versionarse (artefacto de build) |

## 7. Riesgos y consideraciones

- **Invalidación con costo:** `/*` cuenta como una sola ruta inválida en la mayoría de los casos, pero invalidaciones frecuentes tienen costo; agrupar despliegues.
- **Caché agresiva en HTML:** si el HTML se cachea mucho, un despliegue tarda en verse; por eso `max-age=0` en `.html`.
- **Dominio y certificado:** el certificado ACM debe estar en `us-east-1` para CloudFront; el DNS debe apuntar a la distribución antes de validar HTTPS.
- **`.nojekyll`:** deja de ser necesario para S3; se conserva sin efecto para no romper el flujo de GitHub Pages mientras conviva.
