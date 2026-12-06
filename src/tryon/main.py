"""ASGI entry point:  uvicorn tryon.main:app --app-dir src --port 8000 --reload"""
from tryon.api.app import create_app

app = create_app()
