# Shortcuts for macOS / Linux (Windows: use install.bat / run.bat).
.PHONY: install run migrate doctor test invoices maintenance clean

install:           ## create .venv and install everything
	./install.sh

run:               ## start the server
	./run.sh

migrate:           ## apply the database migrations
	.venv/bin/python -m alembic upgrade head

doctor:            ## check the installation and the configuration
	.venv/bin/python -m tryon doctor

test:              ## run the test-suite
	.venv/bin/python -m pip install -q -e ".[dev]"
	.venv/bin/python -m pytest

invoices:          ## make last month's AI-recommendation invoices
	.venv/bin/python -m tryon invoices

maintenance:       ## delete old analytics and stale temporary files
	.venv/bin/python -m tryon maintenance

clean:
	rm -rf .pytest_cache build dist src/*.egg-info
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
