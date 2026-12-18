# Cómo usar las specs en el desarrollo (SDD + TDD Vanilla)

- **Estado:** vigente
- **Fecha:** 2026-12-18
- **Autor:** Equipo Tonal-Tech
- **Aplica a:** todo el repositorio (`docs/specs/`)

## 1. Para qué sirve este apartado

Este documento es la **guía de uso** del sistema de especificaciones del proyecto. Define cómo se escribe una spec, en qué estado está, quién la aprueba, cómo se convierte en código y cómo se verifica. No describe funcionalidad: describe **el proceso**.

Regla base del proyecto: **ninguna funcionalidad se codifica sin una spec aprobada**. La spec es el contrato; el código es su implementación; los tests son la prueba de que el contrato se cumple.

Metodología: **SDD (Specification-Driven Development)** para definir el comportamiento antes de programar + **TDD Vanilla** (casos `Arrange / Act / Assert`, sin frameworks BDD) para verificarlo.

## 2. Reglas del juego

1. **Spec antes que código.** Si algo no está en una spec, no se implementa. Si surge durante la codificación, se actualiza la spec primero.
2. **La aprobación del usuario es el gate.** Una spec en `borrador` o `revisada` no se codifica. Solo `aprobada` habilita la fase de Codificación.
3. **Una sub-spec = una unidad de trabajo entregable.** Debe poder implementarse, probarse y cerrarse en una sesión sin depender de otra sub-spec sin terminar.
4. **Trazabilidad obligatoria.** Cada requisito tiene ID (`R1`, `R2`, …), cada criterio de aceptación referencia requisitos y cada caso de prueba referencia un criterio.
5. **Nada inventado.** La spec se escribe contra el código real del repositorio. Si un endpoint, campo o comportamiento no existe, se dice explícitamente.
6. **Secretos por nombre, nunca por valor.** En specs, docs y CI solo aparecen nombres de variables (`STRIPE_SECRET_KEY`), jamás valores.
7. **Una spec no se reescribe: se versiona.** Los cambios de alcance se registran con fecha dentro de la misma spec (nota de revisión), no borrando el historial.

## 3. Estructura de carpetas y numeración

```
docs/specs/
├── README.md                     ← este documento (guía de uso)
├── 001-analisis-gaps.md          ← spec raíz: visión vs realidad + roadmap
├── 002-... 009-...               ← specs de funcionalidad e infraestructura
├── 010-despliegue-aws-s3-lambda.md
└── specs_funcionalidad/
    ├── 002-cotizacion-b2b/
    │   ├── 002-01-crear-lead-publico.md
    │   └── ...
    ├── 003-tonal-labs/
    ├── 004-academy-cursos-gratuitos/
    └── 010-despliegue-aws/
        ├── 010-01-frontend-s3-cloudfront.md
        └── ...
```

Convenciones:

| Elemento | Convención | Ejemplo |
|----------|------------|---------|
| Spec padre | `NNN-titulo-en-kebab-case.md` | `010-despliegue-aws-s3-lambda.md` |
| Sub-spec | `NNN-MM-titulo-en-kebab-case.md` dentro de `specs_funcionalidad/NNN-titulo/` | `010-01-frontend-s3-cloudfront.md` |
| Numeración | Correlativa de 3 dígitos, sin reutilizar números | `011` es la siguiente libre |
| Sub-specs | Correlativas de 2 dígitos dentro del padre | `010-07` |
| Requisitos | `R1`, `R2`, … dentro de cada spec | `R7` |
| Casos de prueba | `test_<comportamiento_esperado>` en snake_case | `test_webhook_uses_raw_body` |

## 4. Ciclo de vida y estados

| Estado | Significado | Quién lo mueve | Habilita |
|--------|-------------|----------------|----------|
| `borrador` | Escrita, sin revisar contra el código | Autor | Revisión |
| `revisada` | Contrastada contra el código real, sin contradicciones | Autor / revisor | Aprobación |
| `aprobada` | Alcance y criterios aceptados | **Usuario** | Codificación |
| `en codificación` | Implementación en curso | Desarrollador / agente | — |
| `implementada` | Código y tests completos, verificación en verde | Desarrollador / agente | Cierre |
| `cerrada` | Criterios de aceptación marcados y verificados | Usuario | Mantenimiento |

Reglas de transición:

- `borrador → revisada`: se contrastó cada endpoint, campo y comportamiento contra el código; se corrigieron las suposiciones.
- `revisada → aprobada`: solo el usuario. Queda registrada la fecha en la cabecera.
- `aprobada → en codificación`: se escribe primero la sección 6 (casos de prueba) de la sub-spec, luego el código.
- `implementada → cerrada`: todos los `- [x]` de criterios de aceptación con evidencia de ejecución (salida de tests, build o smoke test).

## 5. Plantilla

### 5.1 Spec padre

```markdown
# NNN - Título de la spec

- **Estado:** borrador
- **Fecha:** AAAA-MM-DD
- **Autor:** Equipo Tonal-Tech

## 1. Resumen
Qué problema resuelve y por qué existe esta spec. Una o dos secciones, sin código.

## 2. Objetivos
Lista de resultados medibles.

## 3. Alcance
### Incluye
### Excluye

## 4. Requisitos
| ID | Requisito | Prioridad |
|----|-----------|-----------|
| R1 | ...       | Alta      |

## 5. Diseño / Arquitectura
Diagrama textual, modelos, contratos, decisiones y su justificación.

## 6. Criterios de aceptación
- [ ] Criterio verificable.

## 7. Riesgos y consideraciones
Riesgos técnicos, de negocio, de costo y de seguridad, con mitigación.

## 8. Especificación funcional (SDD)
Por cada unidad: entrada, salida, reglas de negocio y casos borde.

## 9. Casos de prueba (TDD Vanilla)
- `test_nombre_del_caso`: Arrange: ... Act: ... Assert: ...

## 10. Sub-specs
| Sub-spec | Tema | Estado |
|----------|------|--------|
```

### 5.2 Sub-spec

```markdown
# NNN-MM - Título de la sub-spec

- **Spec padre:** [NNN - Título](../../NNN-titulo.md) (secciones: ...)
- **Estado:** borrador
- **Fecha:** AAAA-MM-DD
- **Tipo:** Backend | Frontend | Infraestructura | CI/CD
- **Dependencias:** ...
- **Suite de pruebas sugerida:** `ruta/al/archivo_de_tests`

## 1. Descripción
## 2. Requisitos cubiertos
| ID padre | Requisito | Prioridad |
## 3. Diseño
## 4. Especificación funcional (SDD)
## 5. Criterios de aceptación
## 6. Casos de prueba (TDD Vanilla)
## 7. Riesgos y consideraciones
```

## 6. Flujo de trabajo paso a paso

1. **Planificación.** Se identifica el gap (spec 001) o la necesidad nueva y se le asigna número.
2. **Requerimientos.** Se escriben los `R*` con prioridad y se acota el alcance (incluye / excluye).
3. **Diseño.** Se describe la solución contra el código real: archivos, funciones, contratos, modelos.
4. **Revisión.** Se contrasta con el repositorio y se corrige toda suposición. Estado → `revisada`.
5. **Aprobación.** El usuario aprueba. Estado → `aprobada`. Sin esto no hay código.
6. **Codificación + Pruebas.** Primero los casos de la sección 6, luego el código que los hace pasar.
7. **Deploy.** Se ejecuta el runbook de la spec 009/010 y se registran versión, fecha y responsable.
8. **Mantenimiento.** Se cierran criterios con evidencia y se actualiza `docs/HANDOFF.md`.

## 7. Convenciones de redacción

- **Requisitos:** una sola idea por requisito, verificable, con prioridad `Alta` / `Media` / `Baja`.
- **Criterios de aceptación:** en infinitivo o como hecho comprobable (`El backend responde 401 sin token`), nunca ambiguos (`funciona bien`).
- **Casos de prueba:** nombre en snake_case que describa el resultado esperado; cuerpo con `Arrange`, `Act`, `Assert` explícitos.
- **Casos borde:** se listan siempre (vacío, nulo, límite, duplicado, concurrencia, error del proveedor).
- **Referencias cruzadas:** enlaces relativos a la spec padre y a las specs que dependen; si una spec cambia, se revisan las que la citan.
- **Códigos HTTP:** se documentan explícitamente (401 sin credenciales, 403 sin permiso, 404 inexistente, 409 conflicto, 422 validación).
- **Idioma:** español para el texto; nombres de código, endpoints y variables en su idioma original.

## 8. Checklist de calidad antes de aprobar

- [ ] Todos los requisitos tienen ID y prioridad.
- [ ] El alcance dice qué **no** incluye.
- [ ] Cada endpoint nuevo declara método, ruta, entrada, salida y códigos de error.
- [ ] Cada criterio de aceptación es verificable por un test o un comando.
- [ ] Los casos borde están cubiertos por al menos un caso de prueba.
- [ ] No hay valores de secretos, solo nombres de variables.
- [ ] Las rutas de archivos citadas existen en el repositorio.
- [ ] Las dependencias con otras specs están declaradas y son consistentes.
- [ ] La spec no contradice a su padre ni a la 001.

## 9. Cómo lo usa el agente en una sesión

Patrón de instrucción recomendado:

```text
Retomamos <proyecto>. Lee docs/specs/README.md, docs/HANDOFF.md y
docs/specs/<NNN>-<titulo>.md (sección <X>). Implementa la sub-spec
<NNN-MM> con TDD Vanilla: primero los casos de la sección 6, luego el
código. No salgas del alcance de la sub-spec. Al terminar, ejecuta
<comandos de verificación> y actualiza el estado en la spec y en HANDOFF.
```

Reglas para el agente:

- No implementar nada que no esté en una sub-spec `aprobada`.
- No modificar el alcance sin actualizar la spec y pedir aprobación.
- Reportar el estado real: `escrito` ≠ `probado` ≠ `desplegado`.
- Al cerrar, dejar evidencia (salida de tests, build, smoke) y actualizar `docs/HANDOFF.md`.

## 10. Índice de specs

| Spec | Tema | Estado |
|------|------|--------|
| 001 | Matriz de gaps visión-vs-realidad + roadmap 4 fases | borrador, revisada |
| 002 | Leads y cotización B2B manual | aprobada 2026-10-01 · en codificación |
| 003 | Tonal-Tech Labs | aprobada 2026-10-01 · pendiente de codificar |
| 004 | Cursos gratuitos en Academy | borrador, revisada |
| 005 | Dashboard admin `/admin` | borrador, revisada |
| 006 | Métricas de acceso | borrador, revisada |
| 007 | Endurecimiento y calidad | aprobada 2026-09-29 · implementada |
| 008 | Cotización por IA (Fase 4) | borrador, revisada |
| 009 | Infraestructura, despliegue y operación (VM/contenedores) | borrador, revisada |
| 010 | Despliegue AWS: landing en S3 + backend en API Gateway + Lambda | **aprobada 2026-12-18** · 010-01 a 010-06 implementadas |

## 11. Comandos de verificación

```bash
# Frontend
pnpm run lint
pnpm typecheck
pnpm test
pnpm run build          # genera out/

# Backend
.venv/bin/python -m pytest backend/tests -q

# Inventario de specs
ls docs/specs/*.md docs/specs/specs_funcionalidad/*/
```
