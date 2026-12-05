.PHONY: up down build logs test eval docs-check

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f

test:
	docker compose run --rm api pytest -v

eval:
	docker compose run --rm api python -m eval.run_eval

docs-check:
	python scripts/docs_check.py
