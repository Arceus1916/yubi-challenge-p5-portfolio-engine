.PHONY: setup migrate seed run run-local test lint clean

setup:
	uv sync --frozen

migrate:
	uv run alembic upgrade head

seed:
	uv run python -m scripts.initialize_database

run:
	docker compose up --build

run-local:
	uv run python -m scripts.launch_app

test:
	uv run pytest tests/

lint:
	uv run ruff check src tests scripts

clean:
	docker compose down -v
