from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import jwt
import pytest
from copilot_gateway.app import create_app
from copilot_gateway.runs import RunService
from copilot_gateway.security import AuthConfig, RateLimit
from copilot_llm import LLMResult, QuotaExceeded
from copilot_supervisor.graph import Settings, build_graph
from fastapi.testclient import TestClient
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from test_supervisor import PLAN, FakeLLM, FakeTools

AUTH = AuthConfig(secret="s" * 32, password="correct horse battery")
EXPORT = {**PLAN, "export": True}  # makes the result gate ask for approval


@asynccontextmanager
async def serve(db: Path, var: Path, llm: Any) -> AsyncIterator[RunService]:
    async with AsyncSqliteSaver.from_conn_string(str(var / "cp.sqlite")) as saver:
        yield RunService({"s2": build_graph(llm, FakeTools(), Settings(db), saver)})


@pytest.fixture
def client(small_db: Path, tmp_path: Path, request: pytest.FixtureRequest) -> Iterator[TestClient]:
    llm = getattr(request, "param", FakeLLM(PLAN))
    with TestClient(create_app(AUTH, serve(small_db, tmp_path, llm))) as http:
        yield http


def login(http: TestClient) -> dict[str, str]:
    body = {"username": "demo", "password": AUTH.password}
    token = http.post("/v1/auth/token", json=body).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def follow(http: TestClient, run_id: str, headers: dict[str, str], after: int = -1) -> list[Any]:
    response = http.get(f"/v1/runs/{run_id}/events?after={after}", headers=headers)
    assert response.status_code == 200
    return [json.loads(line[6:]) for line in response.text.splitlines() if line[:6] == "data: "]


def ask(http: TestClient, headers: dict[str, str]) -> str:
    body = {"question": "How many orders?", "strategy": "s2"}
    response = http.post("/v1/runs", json=body, headers=headers)
    assert response.status_code == 202, response.text
    run_id: str = response.json()["run_id"]
    return run_id


def test_a_question_is_answered_with_steps_result_and_cost(client: TestClient) -> None:
    headers = login(client)
    run_id = ask(client, headers)
    events = follow(client, run_id, headers)
    assert [e["node"] for e in events if e["type"] == "step"] == [
        "plan", "generate", "validate", "execute", "gate", "answer",
    ]  # fmt: skip
    run = events[-1]["run"]
    assert (events[-1]["type"], run["status"], run["result"]["rows"]) == ("done", "answered", [[2]])
    planner, small_model = (100 * 0.25 + 10 * 1.5) / 1e6, 0.001 * 0.10 / 3600
    assert run["cost_usd"] == pytest.approx(planner + small_model)
    assert client.get(f"/v1/runs/{run_id}", headers=headers).json() == run
    assert follow(client, run_id, headers, after=events[-2]["seq"]) == events[-1:]


@pytest.mark.parametrize("client", [FakeLLM(EXPORT)], indirect=True)
@pytest.mark.parametrize("approved", [True, False])
def test_no_row_leaves_before_approval(client: TestClient, approved: bool) -> None:
    headers = login(client)
    run_id = ask(client, headers)
    events = follow(client, run_id, headers)
    waiting = client.get(f"/v1/runs/{run_id}", headers=headers).json()
    assert (events[-1]["type"], waiting["status"]) == ("approval", "waiting_approval")
    assert "rows" not in json.dumps([e for e in events if e["type"] == "step"])
    assert "result" not in waiting and waiting["approval"]["rows"] == 1  # the count only

    url = f"/v1/runs/{run_id}/approval"
    assert client.post(url, json={"approved": approved}, headers=headers).status_code == 202
    run = follow(client, run_id, headers, after=events[-1]["seq"])[-1]["run"]
    assert run["status"] == ("answered" if approved else "withheld")
    assert ("result" in run) is approved
    assert client.post(url, json={"approved": True}, headers=headers).status_code == 409


def test_a_waiting_run_survives_a_restart(small_db: Path, tmp_path: Path) -> None:
    def app() -> TestClient:
        return TestClient(create_app(AUTH, serve(small_db, tmp_path, FakeLLM(EXPORT))))

    with app() as http:
        headers = login(http)
        run_id = ask(http, headers)
        follow(http, run_id, headers)
    with app() as http:
        assert follow(http, run_id, headers)[-1]["type"] == "approval"
        url = f"/v1/runs/{run_id}/approval"
        assert http.post(url, json={"approved": True}, headers=headers).status_code == 202
        assert follow(http, run_id, headers)[-1]["run"]["result"]["rows"] == [[2]]


class NoQuota(FakeLLM):
    def complete(self, prompt: str, **kwargs: Any) -> LLMResult:
        raise QuotaExceeded("secret detail")


@pytest.mark.parametrize("client", [NoQuota(PLAN)], indirect=True)
def test_a_used_up_quota_is_one_safe_message(client: TestClient) -> None:
    headers = login(client)
    run = follow(client, ask(client, headers), headers)[-1]["run"]
    assert (run["status"], run["error"]) == ("failed", "the daily model quota is used up")


def test_runs_need_a_valid_token_and_a_known_run(client: TestClient) -> None:
    body = {"question": "How many orders?"}
    assert client.post("/v1/runs", json=body).status_code == 401
    forged = jwt.encode(
        {"sub": "demo", "iss": "copilot-gateway", "exp": 2**31}, "x" * 32, algorithm="HS256"
    )
    expired = jwt.encode(
        {"sub": "demo", "iss": "copilot-gateway", "exp": 1}, AUTH.secret, algorithm="HS256"
    )
    for token in (forged, expired, "not-a-token"):
        headers = {"Authorization": f"Bearer {token}"}
        assert client.post("/v1/runs", json=body, headers=headers).status_code == 401
    headers = login(client)
    for path in ("/v1/runs/s2-missing", "/v1/runs/nonsense", "/v1/runs/s2-missing/events"):
        assert client.get(path, headers=headers).status_code == 404
    url = "/v1/runs/s2-missing/approval"
    assert client.post(url, json={"approved": True}, headers=headers).status_code == 404
    assert (
        client.post("/v1/runs", json={"question": "x" * 1001}, headers=headers).status_code == 422
    )


def test_wrong_passwords_are_refused_then_limited(client: TestClient) -> None:
    wrong = {"username": "demo", "password": "guess"}
    codes = [client.post("/v1/auth/token", json=wrong).status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]


def test_unconfigured_gateway_only_answers_health() -> None:
    with TestClient(create_app()) as http:
        assert http.get("/v1/health").status_code == 200
        login_body = {"username": "demo", "password": "x"}
        assert http.post("/v1/auth/token", json=login_body).status_code == 503
        assert http.post("/v1/runs", json={"question": "hi"}).status_code == 503


def test_weak_secrets_are_refused() -> None:
    with pytest.raises(ValueError, match="COP_JWT_SECRET"):
        AuthConfig(secret="short", password="correct horse battery")
    with pytest.raises(ValueError, match="COP_DEMO_PASSWORD"):
        AuthConfig(secret="s" * 32, password="short")


def test_rate_limit_window_slides() -> None:
    now = [0.0]
    limit = RateLimit(2, window_s=10, clock=lambda: now[0])
    assert [limit.allow("a"), limit.allow("a"), limit.allow("a"), limit.allow("b")] == [
        True, True, False, True,
    ]  # fmt: skip
    now[0] = 10.0
    assert limit.allow("a")
