# AGENTS.md

Instrucciones para agentes que trabajen en este repositorio. El alcance de este archivo es todo el árbol del proyecto.

## 1. Mensaje propuesto al terminar una tarea

Al terminar cualquier tarea, **genera y presenta un mensaje propuesto** basado en lo que realmente se hizo, antes de cerrar el turno.

Reglas del mensaje:

- **Formato del repositorio:** `tipo[alcance]: descripción`, igual que el historial (`feat[deploy]: ...`, `feat[newPages]: ...`).
- **Tipos:** `feat`, `fix`, `docs`, `refactor`, `test`, `chore`, `ci`, `infra`.
- **Alcance:** el módulo o carpeta afectada (`deploy`, `specs`, `frontend`, `backend`, `infra`, `ci`).
- **Descripción:** en español, imperativa, una línea, sin punto final, máximo ~72 caracteres.
- **Cuerpo opcional:** solo si aporta; lista de cambios agrupados por área y, si aplica, el estado real (`escrito` / `probado` / `desplegado`).
- **Fidelidad:** el mensaje describe únicamente lo verificado. No incluyas archivos, rutas ni resultados que no existan.
- **Sin secretos:** nunca incluyas valores de variables de entorno, claves ni tokens.
- **Es una propuesta:** no ejecutes `git commit` ni `git push` sin que el usuario lo pida. Si falta identidad de git, pide nombre y correo.

Formato de presentación:

```text
Mensaje propuesto:
<tipo>[<alcance>]: <descripción>

<cuerpo opcional>
```

## 2. Comandos de verificación

```bash
pnpm run lint
pnpm run typecheck
pnpm test
pnpm run build          # genera out/
.venv/bin/python -m pytest backend/tests -q
```

## 3. Contexto del proyecto

- Frontend Next.js con `output: "export"`; `basePath` se controla con `NEXT_PUBLIC_BASE_PATH` (vacío para S3/CloudFront, `/tonal-tech-landing` para GitHub Pages).
- Backend FastAPI en `backend/`.
- Especificaciones en `docs/specs/`; la guía de uso es `docs/specs/README.md`. Ninguna funcionalidad se codifica sin una sub-spec aprobada.
- Infraestructura de despliegue en `infra/`.
- Estado y siguiente paso en `docs/HANDOFF.md`.
