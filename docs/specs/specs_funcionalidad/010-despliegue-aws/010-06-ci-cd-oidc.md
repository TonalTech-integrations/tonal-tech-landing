# 010-06 - CI/CD con OIDC

- **Spec padre:** [010 - Despliegue en AWS](../../010-despliegue-aws-s3-lambda.md) (secciones: 5.8, 5.9, 8.8, 6, 7)
- **Estado:** implementada (2026-12-18) — pendiente la verificación en AWS
- **Fecha:** 2026-12-18
- **Tipo:** CI/CD
- **Dependencias:** 010-01 (frontend), 010-03 (API)
- **Suite de pruebas sugerida:** `backend/tests/test_ci_workflow.py`

## 1. Descripción

Sustituye el despliegue actual a GitHub Pages por un pipeline que publica el frontend en S3 + CloudFront y el backend en Lambda + API Gateway, autenticándose con OIDC y sin claves AWS de larga vida. Conserva los jobs de calidad existentes (`backend-tests`, `frontend-checks`) como compuerta obligatoria.

## 2. Requisitos cubiertos

| ID padre | Requisito | Prioridad |
|----------|-----------|-----------|
| R12 | Despliegue automatizado con GitHub Actions y OIDC, sin claves AWS de larga vida | Alta |
| R14 | Rollback por componente documentado y probado | Alta |
| R16 | Health check tras cada despliegue | Media |

## 3. Diseño

**Autenticación.** `permissions: id-token: write` + `aws-actions/configure-aws-credentials@v4` con `role-to-assume: arn:aws:iam::<cuenta>:role/gha-tonal-tech-<ambiente>`. Sin `AWS_ACCESS_KEY_ID` ni `AWS_SECRET_ACCESS_KEY` en secrets.

**Jobs.**

| Job | Depende de | Acción |
|-----|------------|--------|
| `backend-tests` | — | `pytest backend/tests` (existente) |
| `frontend-checks` | — | `lint` + `typecheck` + `test` (existente) |
| `build-frontend` | `frontend-checks` | `pnpm run build` con `NEXT_PUBLIC_BASE_PATH` y `NEXT_PUBLIC_API_BASE_URL` del ambiente |
| `deploy-frontend` | `build-frontend` | `aws s3 sync out/ s3://<bucket> --delete` + invalidación `/*` |
| `package-lambda` | `backend-tests` | zip del backend + dependencias |
| `deploy-lambda` | `package-lambda`, `deploy-frontend` | `update-function-code`, `publish-version`, `update-alias live` |
| `smoke` | `deploy-lambda` | `GET /` y un endpoint autenticado contra la API |

**Ambientes.** `staging` se despliega tras merge a `main`; `prod` usa un GitHub Environment con revisores obligatorios y `workflow_dispatch` o aprobación manual, coherente con 009 §5.7. Los GitHub Environments `staging` y `prod` deben existir y estar configurados **antes** de crear el rol OIDC y de activarlo: la condición `sub` del rol exige `repo:<owner>/<repo>:environment:<ambiente>`, pero esa condición no comprueba las reglas de protección de GitHub. En ambos environments las ramas seleccionadas se limitan a `main`, sin tags; en `prod` se exige aprobación de revisores. El rol no recibe parámetro de rama: la protección de rama vive en el workflow (`if: github.ref == 'refs/heads/main'` en `build-frontend` y `deploy-frontend`) y en la política de despliegue del environment.

**Versionado.** El artefacto del frontend se conserva por sha en un prefijo `releases/<sha>/` del bucket de despliegue (o se re-sincroniza desde el commit anterior) para permitir rollback. El Lambda publica una versión por despliegue y el alias `live` apunta a la vigente.

**Migraciones.** El job `deploy-lambda` ejecuta `python -m backend.scripts.init_db` contra la base del ambiente antes de mover el alias.

## 4. Especificación funcional (SDD)

- **Entrada:** push a `main` (staging) o aprobación manual (prod).
- **Salida:** frontend y backend en la versión del commit, smoke test en verde.
- **Reglas de negocio:**
  - Si `backend-tests` o `frontend-checks` fallan, no se despliega nada.
  - El despliegue de producción exige aprobación y deja registro (sha, fecha, responsable).
  - La invalidación de CloudFront ocurre solo si el `s3 sync` terminó bien.
  - El alias `live` se mueve únicamente después de publicar la versión y migrar la base.
  - El smoke test fallido dispara rollback automático del alias.
- **Casos borde:** reintento de un job ya desplegado (idempotente); invalidación con distribución en progreso (esperar); versión anterior eliminada (republicar desde el sha); secreto ausente (el job falla antes de tocar AWS).

## 5. Criterios de aceptación

- [x] El workflow usa OIDC y no contiene claves AWS estáticas.
- [x] `deploy-frontend` y `deploy-lambda` dependen de los jobs de tests.
- [x] El job de producción exige aprobación manual.
- [x] El frontend se sincroniza con `--delete` y se invalida `/*`.
- [x] El Lambda publica versión y actualiza el alias `live`.
- [x] El smoke test valida `GET /` tras el despliegue.
- [x] Un smoke test fallido revierte el alias a la versión anterior.
- [ ] Los GitHub Environments `staging` y `prod` se configuran antes de crear y activar el rol, con ramas limitadas a `main` sin tags y aprobación obligatoria en `prod`.
- [x] El rol OIDC no acepta parámetro de rama y su `sub` es exacto a `repo:<owner>/<repo>:environment:<ambiente>` con `StringEquals`, sin comodines.
- [x] `build-frontend` y `deploy-frontend` se bloquean fuera de `main`, incluso con `workflow_dispatch`, y ningún job de despliegue queda sin esa compuerta.
- [x] `build-frontend` declara el mismo environment que el despliegue para leer `vars.API_BASE_URL` y falla si está vacía o apunta a localhost.

Verificado el 2026-12-18 con 30 casos en `backend/tests/test_ci_workflow.py`. La ejecución real del pipeline queda pendiente de crear el rol OIDC y los stacks en AWS.

## 6. Casos de prueba (TDD Vanilla)

- `test_workflow_uses_oidc_not_static_keys`: Arrange: workflow. Act: inspeccionar credenciales. Assert: `role-to-assume` presente y sin `AWS_ACCESS_KEY_ID`.
- `test_deploy_requires_tests_to_pass`: Arrange: jobs. Act: inspeccionar `needs`. Assert: dependen de `backend-tests` y `frontend-checks`.
- `test_prod_deploy_requires_manual_approval`: Arrange: job de producción. Act: inspeccionar. Assert: environment con revisores y sin disparo automático.
- `test_frontend_deploy_invalidates_cloudfront`: Arrange: job de frontend. Act: inspeccionar pasos. Assert: invalidación `/*` tras `s3 sync`.
- `test_frontend_sync_deletes_stale_objects`: Arrange: job de frontend. Act: inspeccionar comando. Assert: incluye `--delete`.
- `test_lambda_deploy_updates_alias`: Arrange: job de backend. Act: inspeccionar pasos. Assert: publica versión y actualiza alias `live`.
- `test_migrations_run_before_alias_update`: Arrange: job de backend. Act: inspeccionar orden. Assert: `init_db` antes de `update-alias`.
- `test_smoke_test_hits_health_endpoint`: Arrange: despliegue completado. Act: smoke. Assert: `GET /` devuelve 200 en menos de 60 s.
- `test_failed_smoke_triggers_alias_rollback`: Arrange: smoke fallido simulado. Act: ejecutar pipeline. Assert: el alias vuelve a la versión anterior.
- `test_no_aws_keys_in_repository`: Arrange: árbol del repo. Act: grep de patrones `AKIA` y `aws_secret_access_key=`. Assert: cero coincidencias con valores.
- `test_oidc_template_has_no_branch_parameter`: Arrange: `infra/cloudformation/oidc.yaml`. Act: inspeccionar parámetros. Assert: no existe `GitHubBranch`.
- `test_oidc_template_uses_string_equals_for_aud_and_sub`: Arrange: política de confianza del rol. Act: inspeccionar `Condition`. Assert: `aud` y `sub` bajo `StringEquals`, sin `StringLike`.
- `test_oidc_template_scopes_sub_to_environment`: Arrange: condición `sub`. Act: inspeccionar. Assert: `repo:${GitHubOwner}/${GitHubRepo}:environment:${Environment}`, sin comodines ni rama alternativa.
- `test_build_frontend_guards_main_branch`: Arrange: job `build-frontend`. Act: inspeccionar `if`. Assert: exige `github.ref == 'refs/heads/main'` sin excepción para `workflow_dispatch`.
- `test_deploy_frontend_guards_main_branch`: Arrange: job `deploy-frontend`. Act: inspeccionar `if`. Assert: misma compuerta de rama.
- `test_deploy_chain_has_no_branch_bypass`: Arrange: cadena `needs` de despliegue. Act: recorrer dependencias. Assert: todo job de despliegue alcanza una compuerta de rama.
- `test_build_frontend_uses_environment_variables`: Arrange: job `build-frontend`. Act: inspeccionar `environment`. Assert: mismo environment que `deploy-frontend` para leer `vars.API_BASE_URL`.
- `test_build_frontend_fails_without_api_base_url`: Arrange: paso de build. Act: inspeccionar comandos. Assert: falla si la URL está vacía o apunta a localhost antes de `pnpm run build`.

## 6.1 Artefactos implementados (2026-12-18)

| Archivo | Contenido |
|---------|-----------|
| `.github/workflows/deploy-aws.yml` | 7 jobs con OIDC, artefactos, compuerta de rama `main` en build y despliegue del frontend, migración antes del alias y rollback en el smoke |
| `infra/cloudformation/oidc.yaml` | Proveedor OIDC opcional y rol `gha-tonal-tech-<ambiente>` con `sub` exacto a `repo:<owner>/<repo>:environment:<ambiente>` bajo `StringEquals`, sin parámetro de rama |
| `backend/tests/test_ci_workflow.py` | 30 casos sobre el workflow, la plantilla OIDC y el árbol del repositorio |
| `infra/README.md` | §9 documenta los GitHub Environments previos, el rol, las variables y los secrets por environment |

## 7. Riesgos y consideraciones

- **Rol OIDC mal acotado:** la condición `sub` debe limitar el environment; un rol abierto permite desplegar desde cualquier fork. Al no existir parámetro de rama, la protección de rama depende del `if` del workflow y de la política de despliegue del environment: si se retira esa compuerta, `workflow_dispatch` podría desplegar desde otra rama.
- **Environment sin configurar:** GitHub puede crear automáticamente un entorno sin reglas de protección al referenciarlo. Configurar y comprobar las reglas antes de habilitar el rol.
- **Invalidaciones frecuentes:** agrupar despliegues para no incurrir en costo innecesario.
- **Migraciones desde el runner:** requieren conectividad a la base; si está en VPC privada, se ejecuta dentro de un Lambda o un bastión.
- **Rollback del frontend:** depende de conservar el artefacto anterior; sin versionado por sha, el rollback exige re-ejecutar el workflow del commit previo.
