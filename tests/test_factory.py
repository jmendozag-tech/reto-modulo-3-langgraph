"""Comprueba rutas, aprobación persistente y compuertas de la fábrica."""

import json
from unittest.mock import Mock

import pytest
from anthropic.types import ToolUseBlock
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import ValidationError

from factory import graph
from factory.__main__ import main, provider_for
from factory.contracts import CASES, Policy, Review, Suite
from factory.providers import AnthropicProvider, FixtureProvider
from factory.verification import (
    Verification,
    docker_command,
    emit,
    files_to_verify,
    integrity_ok,
    run_checks,
)

CONFIG = {"configurable": {"thread_id": "a" * 32}}
STORY = {
    "id": "HU-01",
    "feature": "secure_auth",
    "description": "Como usuario quiero registro e ingreso con JWT y cierre de sesión seguro.",
}
STATE = {"story": STORY, "run_id": "a" * 32, "mode": "fixture", "runner": "local"}
POLICY = Policy(min_password=14, token_ttl=600, ip_limit=8, account_limit=5, window_seconds=120)


def test_approved_flow_runs_all_five_roles(tmp_path, monkeypatch):
    monkeypatch.setattr(graph, "run_checks", lambda *_: Verification(True, "tests_ok"))
    pipeline = graph.build_graph(FixtureProvider(), tmp_path, InMemorySaver())
    paused = pipeline.invoke(STATE, CONFIG)
    assert paused["status"] == "awaiting_approval"
    assert not (tmp_path / "candidate").exists()
    result = pipeline.invoke(Command(resume=True), CONFIG)
    assert result["status"] == "ready"
    assert result["trace"] == [
        "supervisor:input_accepted",
        "analista:spec_validated",
        "planificador:plan_validated",
        "humano:approved",
        "implementador:code_generated",
        "tester:tests_ok",
        "revisor:approved",
        "supervisor:ready",
    ]
    assert "MIN_PASSWORD = 14" in (tmp_path / "candidate/authapp/policy.py").read_text()
    assert "14 caracteres" in (tmp_path / "candidate/README.md").read_text(encoding="utf-8")
    report = json.loads((tmp_path / "report.json").read_text())
    assert report["tests_passed"] is True


def test_human_rejection_has_no_product(tmp_path):
    pipeline = graph.build_graph(FixtureProvider(), tmp_path, InMemorySaver())
    pipeline.invoke(STATE, CONFIG)
    result = pipeline.invoke(Command(resume=False), CONFIG)
    assert result["status"] == "rejected"
    assert not (tmp_path / "candidate").exists()


def test_invalid_input_never_reaches_provider(tmp_path):
    provider = Mock()
    pipeline = graph.build_graph(provider, tmp_path, InMemorySaver())
    story = {**STORY, "description": "Esto es un caso negativo con una referencia a .env"}
    result = pipeline.invoke({**STATE, "story": story}, CONFIG)
    assert result["status"] == "blocked"
    assert "input_rejected" in (tmp_path / "audit.jsonl").read_text()
    provider.propose.assert_not_called()


def test_implementation_cannot_override_approved_policy(tmp_path):
    class ChangesPlan(FixtureProvider):
        def propose(self, role, schema, data):
            if role == "implementador":
                return POLICY.model_copy(update={"min_password": 23})
            return super().propose(role, schema, data)

    pipeline = graph.build_graph(ChangesPlan(), tmp_path, InMemorySaver())
    pipeline.invoke(STATE, CONFIG)
    result = pipeline.invoke(Command(resume=True), CONFIG)
    assert result["status"] == "blocked"
    assert result["reason"] == "unapproved_policy"
    assert not (tmp_path / "candidate").exists()


def test_positive_review_cannot_override_failed_tests(tmp_path, monkeypatch):
    class AlwaysApproves(FixtureProvider):
        def propose(self, role, schema, data):
            if role == "revisor":
                return Review(approved=True, reason="Respuesta simulada del revisor")
            return super().propose(role, schema, data)

    monkeypatch.setattr(graph, "run_checks", lambda *_: Verification(False, "tests_failed"))
    pipeline = graph.build_graph(AlwaysApproves(), tmp_path, InMemorySaver())
    pipeline.invoke(STATE, CONFIG)
    assert pipeline.invoke(Command(resume=True), CONFIG)["status"] == "failed"


def test_cli_persists_checkpoint_and_resumes_separately(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(graph, "run_checks", lambda *_: Verification(True, "tests_ok"))
    story = tmp_path / "story.json"
    story.write_text(json.dumps(STORY))
    prefix = ["--out", str(tmp_path / "runs")]
    assert main([*prefix, "start", str(story)]) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["status"] == "awaiting_approval"
    assert main([*prefix, "status", first["run_id"]]) == 0
    assert json.loads(capsys.readouterr().out)["plan"] == first["plan"]
    assert main([*prefix, "resume", first["run_id"], "approve"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "ready"
    assert main([*prefix, "resume", first["run_id"], "approve"]) == 2


def test_hardened_provider_accepts_only_a_single_validated_tool_result():
    client = Mock()
    result = ToolUseBlock(
        id="example", input=POLICY.model_dump(), type="tool_use", name="submit_result"
    )
    client.messages.create.return_value = Mock(content=[result], stop_reason="tool_use")
    provider = AnthropicProvider("test-model", client)
    assert provider.propose("implementador", Policy, POLICY.model_dump()) == POLICY
    arguments = client.messages.create.call_args.kwargs
    assert arguments["max_tokens"] == 1000
    assert "no confiable" in arguments["system"]
    assert [tool["name"] for tool in arguments["tools"]] == ["submit_result"]
    client.messages.create.return_value.content = [result, result]
    with pytest.raises(ValueError, match="contrato"):
        provider.propose("implementador", Policy, {})
    with pytest.raises(ValueError, match="docker"):
        provider_for("anthropic", "local")


def test_contract_rejects_missing_cases_and_unsafe_limits():
    with pytest.raises(ValidationError):
        Suite(cases=["login"] * len(CASES))
    with pytest.raises(ValidationError):
        Policy.model_validate({**POLICY.model_dump(), "token_ttl": 901})


def test_verification_rejects_unexpected_files_before_executing(tmp_path):
    suite = Suite(cases=list(CASES))
    target = tmp_path / "candidate"
    emit(target, POLICY, suite)
    expected = files_to_verify(POLICY, suite)
    assert integrity_ok(target, expected)
    (target / "unexpected.txt").write_text("archivo ajeno")
    assert not integrity_ok(target, expected)
    assert run_checks(target, tmp_path / "test.log", POLICY, suite, "local").reason == (
        "integrity_check_failed"
    )


def test_sandbox_command_hardens_runtime(tmp_path):
    command = docker_command("docker", tmp_path, "m3-test")
    assert set(command) >= {
        "--network=none",
        "--read-only",
        "--pull=never",
        "--user=10001:10001",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges=true",
    }
    assert any("target=/work,readonly" in argument for argument in command)
    assert "--privileged" not in command
