"""Inicializa el esquema de base de datos y siembra el catálogo de cursos.

Se ejecuta como paso único del despliegue, no en el arranque de la aplicación:

    python -m backend.scripts.init_db

Es idempotente: crea las tablas que falten, agrega columnas nuevas y siembra
los cursos solo si no existen.
"""

from backend.services.persistence import init_db


def main() -> None:
    init_db()
    print("OK: esquema de base de datos inicializado")


if __name__ == "__main__":
    main()
