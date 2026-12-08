import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from httpx import ReadTimeout
from pydantic import BaseModel, ValidationError

from app import config
from app.api import routes
from app.main import app
from app.reasoning.llm_client import StructuredLLM
from app.reasoning.tree_generator import generate_tree, validate_citations
from app.schemas import InvestigationNode, ReadOnlyCheck

SAMPLE = {
    "service": "checkout-api",
    "symptoms": "Checkout requests return HTTP 504 after session lookups slow down. Auth pool waiters are rising.",
    "logs": "00:00 redis-session connection limit reached\n+02m15s auth-service connection pool exhausted\n"
            "+03m30s checkout-api HTTP 504",
}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(config, "MODE", "demo")
    routes._engine.cache_clear()
    routes.sessions.clear()
    with TestClient(app) as client:
        yield client


@pytest.mark.parametrize("scenario", json.loads((
    Path(__file__).resolve().parents[2] / "frontend/src/api/scenarios.json"
).read_text(encoding="utf-8")), ids=lambda scenario: scenario["id"])
def test_workspace_scenario_retrieves_its_evidence(client, scenario):
    response = client.post("/api/investigate", json={k: scenario[k] for k in ("service", "symptoms", "logs")})
    assert response.status_code == 200, response.text
    state = response.json()
    cases = state["comparable_cases"]
    assert all(c["env"] == "sandbox" for c in cases)
    if scenario["id"] == "redis-50":
        assert cases[0]["doc_id"] == "INC-2026-116"
        assert any(a["classification"] == "conflicting" and set(a["doc_ids"]) == {"RB-2024-019", "PM-2026-041"}
                   for a in state["conflict_alerts"])
    elif scenario["id"] == "auth-restarts":
        db, auth = state["investigation_tree"][:2]
        assert [db["root_cause_class"], auth["root_cause_class"]] == ["orders-database-unavailable", "auth-container-memory"]
        revised = client.post("/api/feedback", json={
            "session_id": state["session_id"], "node_id": db["node_id"], "decision": "ruled_out",
            "pasted_output": scenario["observations"]["postgres-orders"],
        })
        assert revised.status_code == 200, revised.text
        assert revised.json()["investigation_tree"][0]["node_id"] == auth["node_id"]
    else:
        assert cases[0]["doc_id"] == "INC-2026-119"
        assert not state["cross_env_fallback_warning"]


@pytest.mark.parametrize("command", [
    "kubectl delete pods --all", "kubectl logs -n sandbox deployment/auth-service --tail=100 | sh",
    "kubectl apply -f input.yaml", "redis-cli FLUSHALL", "kubectl exec x -- sh", "kubectl rollout restart deploy/x",
    "kubectl top pods -n sandbox -l app=auth-service\nwhoami", "kubectl get pods --context=prod",
])
def test_diagnostics_reject_unapproved_commands(command):
    with pytest.raises(ValidationError):
        ReadOnlyCheck(description="Read logs", command=command, expected_if_true="A timeout appears.")


def test_decision_survives_rerank_and_export(client):
    response = client.post("/api/investigate", json=SAMPLE)
    assert response.status_code == 200, response.text
    workspace = response.json()
    root = workspace["investigation_tree"][0]
    child = root["sub_hypotheses"][0]
    key = workspace["session_id"]
    first = {"session_id": key, "node_id": child["node_id"], "decision": "confirmed",
             "operator_notes": "Operator matched these timestamps.", "pasted_output": "+03m30s HTTP 504"}
    assert client.post("/api/feedback", json=first).status_code == 200
    second = {"session_id": key, "node_id": root["node_id"], "decision": "ruled_out",
              "operator_notes": "Independent check ruled out this cause.", "pasted_output": "Healthy utilization"}
    updated = client.post("/api/feedback", json=second)
    assert updated.status_code == 200, updated.text
    assert client.post("/api/feedback", json=second).json() == updated.json()
    assert client.post("/api/feedback", json={**second, "decision": "confirmed"}).status_code == 409
    report = client.post("/api/escalate", json={"session_id": key, "format": "json"}).json()
    assert report["confirmed"][0]["read_only_check"] == child["read_only_check"]
    assert report["ruled_out"][0]["pasted_output"] == "Healthy utilization"
    assert report["escalation_target"]["owning_team"] == workspace["incident_context"]["owning_team"]
    for citation in report["citations"]:
        chunk = client.get(f"/api/sessions/{key}/sources/{citation['chunk_id']}").json()
        assert chunk["doc_id"] == citation["doc_id"]
    assert client.get(f"/api/sessions/{key}").json() == updated.json()
    md = client.post("/api/escalate", json={"session_id": key})
    assert "attachment" in md.headers["content-disposition"]
    assert "Operator matched these timestamps." in md.text
    assert "Healthy utilization" in md.text


def test_fabricated_citations_are_removed_from_both_levels(client):
    data = client.post("/api/investigate", json=SAMPLE).json()
    sources = routes.sessions[data["session_id"]].sources
    root = InvestigationNode.model_validate(data["investigation_tree"][0])
    root.citations[0].title = "Fabricated source title"
    root.sub_hypotheses[0].citations = [root.citations[0].model_copy(update={"chunk_id": "invented-id"})]
    result = validate_citations([root], sources)
    assert result[0].citations[0].title == sources[root.citations[0].chunk_id].title
    assert not result[0].sub_hypotheses
    root.citations = [root.citations[0].model_copy(update={"chunk_id": "invented-id"})]
    assert validate_citations([root], sources) == []


def test_live_contract_requires_each_branch_and_limits_citations_to_its_sources(client):
    data = client.post("/api/investigate", json=SAMPLE).json()
    session = routes.sessions[data["session_id"]]
    class SchemaProbe:
        def ask(self, schema, instruction, evidence):
            with pytest.raises(ValidationError):
                schema.model_validate({})
            answer = {}
            for key, branch in evidence["branches"].items():
                check = {"hypothesis": "Could the history explain the observed timing?",
                         "chunk_ids": [branch["sources"][0]["chunk_id"]],
                         "diagnostic": "logs", "observation": "The first timeout follows a dependency warning."}
                answer[key] = {**check, "children": [check]}
            valid = schema.model_validate(answer)
            answer["branch_1"]["chunk_ids"] = ["made-up-source"]
            with pytest.raises(ValidationError):
                schema.model_validate(answer)
            return valid
    state = session.state
    nodes = generate_tree(state.incident_context, state.comparable_cases, list(session.sources.values()),
                          state.conflict_alerts, [], SchemaProbe())
    assert nodes and all(n.sub_hypotheses and n.citations for n in nodes)


def test_failed_feedback_keeps_original_evidence(client, monkeypatch):
    original = client.post("/api/investigate", json=SAMPLE).json()
    key = original["session_id"]
    def fail(*args):
        raise RuntimeError("Temporary retrieval failure")
    monkeypatch.setattr(routes, "investigate", fail)
    failed = client.post("/api/feedback", json={"session_id": key, "node_id": original["investigation_tree"][0]["node_id"],
                                                 "decision": "ruled_out"})
    assert failed.status_code == 503
    assert client.get(f"/api/sessions/{key}").json() == original
    assert routes.sessions[key].rejected_vectors == []


def test_no_precedent_and_unknown_service(client):
    assert client.post("/api/investigate", json={**SAMPLE, "service": "external"}).status_code == 422
    state = client.post("/api/investigate", json={**SAMPLE, "symptoms": "xyzzyplugh", "logs": ""}).json()
    assert state["low_precedent_warning"] and not state["investigation_tree"]
    assert client.get(f"/api/sessions/{state['session_id']}/sources/unknown").status_code == 404


def test_ingest_publishes_only_the_configured_corpus(client, monkeypatch):
    assert client.post("/api/ingest").status_code == 409
    monkeypatch.setattr(config, "MODE", "live")
    called = []
    def publish(data, url, collection):
        called.append((data, url, collection))
        return 149
    monkeypatch.setattr(routes, "build_index", publish)
    response = client.post("/api/ingest")
    assert response.json() == {"collection": config.COLLECTION, "indexed_chunks": 149}
    assert called == [(config.DATA_DIR, config.QDRANT_URL, config.COLLECTION)]


def test_interrupted_model_request_retries_with_the_same_schema():
    class Answer(BaseModel):
        observation: str
    llm = StructuredLLM.__new__(StructuredLLM)
    llm.model = "qwen3:8b"
    llm.client = Mock()
    llm.client.chat.side_effect = [
        ReadTimeout("Local service suspended"),
        SimpleNamespace(message=SimpleNamespace(content='{"observation":"Timeouts follow pool waits."}')),
    ]
    result = llm.ask(Answer, "Describe the evidence.", {"signature": "pool wait"})
    assert result.observation == "Timeouts follow pool waits."
    calls = llm.client.chat.call_args_list
    assert len(calls) == 2 and calls[0].kwargs == calls[1].kwargs
    assert calls[1].kwargs["think"] is False
    assert calls[1].kwargs["format"] == Answer.model_json_schema()
