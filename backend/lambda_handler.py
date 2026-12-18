"""Adaptador de AWS Lambda para la aplicación FastAPI.

Expone un único `handler` que traduce eventos de API Gateway (payload 2.0)
al protocolo ASGI que consume `backend.main:app`.
"""

from mangum import Mangum

from backend.main import app

handler = Mangum(app, lifespan="auto")
