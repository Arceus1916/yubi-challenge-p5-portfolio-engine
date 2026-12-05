.PHONY: setup migrate seed run test lint clean

setup:
	uv sync --frozen

migrate:
	uv run alembic upgrade head

seed:
	uv run python -m scripts.initialize_database

run:
	docker compose up --build

test:
	uv run pytest tests/

lint:
	uv run ruff check src tests scripts

clean:
	docker compose down -v
