.PHONY: install seed api web dev test eval mcp

install:
	cd backend && uv sync --extra dev
	cd frontend && npm install

seed:
	cd backend && uv run kiro-seed

api:
	cd backend && uv run uvicorn kiro.main:app --host 0.0.0.0 --port 8000

web:
	cd frontend && npm run dev -- --host

dev:
	$(MAKE) -j2 api web

test:
	cd backend && DATABASE_URL=sqlite:///:memory: uv run pytest -q
	cd frontend && npm run typecheck

eval:
	cd backend && uv run python -m evals.runner

mcp:
	cd backend && uv run kiro-mcp
