# Cost-aware analytics copilot

Can a routed system (a small fine-tuned SQL model for routine queries, Gemini for the rest) match a
Gemini-only agent at a fraction of the cost? This project builds that system over MCP tools and
measures it. It is under construction: **no results yet**. Design: [`docs/design/COP-1_design.md`](docs/design/COP-1_design.md).

Built so far (COP-1): the Olist warehouse in DuckDB, the question-set tooling (drafting, gold-SQL
checks, review sheet) and an empty three-service Compose stack.

## Setup

Needs Python 3.12 (through [`uv`](https://docs.astral.sh/uv/)) and Docker.

```sh
uv sync
uv run python -m copilot_warehouse build   # downloads Olist (45 MB, no account) into data/
uv run pytest
docker compose up -d --build --wait        # gateway on http://127.0.0.1:8080/v1/health
```

## Question set

Drafting needs `COP_GEMINI_API_KEY` and the Version-Aware RAG API (`vrag serve`) on port 8000.

```sh
uv run python -m copilot_eval draft     # top up the quotas; cached and resumable
uv run python -m copilot_eval export    # eval/questions/review.csv
uv run python -m copilot_eval apply     # after marking approve / reject
uv run python -m copilot_eval verify    # gold SQL still gives the stored answers
uv run python -m copilot_eval freeze    # hash the test split once all are reviewed
```

## Data licence

The [Olist dataset](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) is
**CC BY-NC-SA 4.0** (non-commercial, share-alike). It is downloaded by you, never committed here and
never baked into an image. Gold answers in `eval/questions/` are derived from it and carry the same
licence. Documentation quotes are from the DuckDB documentation (MIT).

Code: MIT, see [`LICENSE`](LICENSE).
