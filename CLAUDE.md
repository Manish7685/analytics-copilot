# analytics-copilot (COP)

Project rules are in the workspace `CLAUDE.md`; status in `../EXECUTION_TRACKER.md`; design in
`docs/design/COP-1_design.md`. A `uv` workspace: `packages/{warehouse,llm,common,supervisor}`,
`eval`, `apps/gateway`, `services/{mcp-sql,mcp-docs}`. Run `uv` as `python -m uv`.

| Task | Command |
|---|---|
| Setup | `python -m uv sync` |
| Warehouse | `python -m uv run python -m copilot_warehouse build` |
| Tests | `python -m uv run pytest` |
| One test | `python -m uv run pytest tests/test_eval.py::test_result_matching` |
| Lint, format, types | `python -m uv run pre-commit run --all-files` |
| Questions | `python -m uv run python -m copilot_eval {draft,export,apply,verify,status,freeze,run,score,ceiling}` |
| Ask (terminal) | `python -m uv run python -m copilot_supervisor "question"` (see README) |
| Stack | `docker compose up -d --build --wait` |

Never commit `data/` (Olist, CC BY-NC-SA) or `.env`.
