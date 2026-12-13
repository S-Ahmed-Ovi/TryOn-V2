"""Entry point of the live-camera tracking process:  uvicorn tryon.tracking_main:app --app-dir src --port 8001"""
from tryon.api.tracking_app import create_tracking_app

app = create_tracking_app()
