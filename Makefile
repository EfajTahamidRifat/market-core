.PHONY: install test lint check run worker beat migrate openapi

install:
	pip install -r requirements-dev.txt

test:
	pytest --cov

lint:
	ruff check . && ruff format --check . && mypy app && bandit -q -r app

check: lint test
	pip-audit -r requirements.txt

run:
	flask run --port 8000

worker:
	celery -A app.tasks worker --loglevel=INFO

beat:
	celery -A app.tasks beat --loglevel=INFO

migrate:
	flask db upgrade

openapi:
	flask export-openapi
