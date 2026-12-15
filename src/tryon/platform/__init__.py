"""Multi-category core: category registry, tracking configuration, 3D asset inspection.

Pure Python (numpy only). Nothing here imports FastAPI or SQLAlchemy, so every rule can be unit-tested on its own and
reused by the API, the CLI and the tests.
"""
