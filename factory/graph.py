"""Grafo supervisor con cinco agentes especializados y compuertas explícitas."""

from operator import add
from pathlib import Path
from typing import Annotated, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from factory.contracts import Plan, Policy, Review, Spec, Story, Suite
from factory.providers import Provider
from factory.security import audit, is_allowed
from factory.verification import Runner, emit, json_file, run_checks

Status = Literal["blocked", "awaiting_approval", "approved", "rejected", "failed", "ready"]


class State(TypedDict, total=False):
    """Expediente serializable que viaja entre nodos y checkpoints."""

    story: dict
    run_id: str
    mode: str
    runner: Runner
    spec: dict
    plan: dict
    policy: dict
    cases: list[str]
    manifest: dict[str, str]
    passed: bool
    reason: str
    review: dict
    status: Status
    trace: Annotated[list[str], add]


def build_graph(provider: Provider, directory: Path, checkpointer):
    """Ensambla el flujo y obliga a pasar por la aprobación y la verificación."""
    work = directory / "candidate"
    audit_path = directory / "audit.jsonl"

    def event(node: str, decision: str) -> list[str]:
        audit(audit_path, node, decision)
        return [f"{node}:{decision}"]

    def validate(state: State) -> State:
        if not is_allowed(Story.model_validate(state["story"])):
            return {
                "status": "blocked",
                "reason": "input_rejected",
                "trace": event("supervisor", "input_rejected"),
            }
        return {"trace": event("supervisor", "input_accepted")}

    def analyst(state: State) -> State:
        spec = provider.propose("analista", Spec, state["story"])
        value = spec.model_dump()
        json_file(directory / "spec.json", value)
        return {"spec": value, "trace": event("analista", "spec_validated")}

    def planner(state: State) -> State:
        plan = provider.propose("planificador", Plan, state["spec"])
        value = plan.model_dump()
        json_file(directory / "plan.json", value)
        return {
            "plan": value,
            "status": "awaiting_approval",
            "trace": event("planificador", "plan_validated"),
        }

    def approval(state: State) -> State:
        decision = interrupt(
            {"question": "¿Apruebas generar la API con este plan?", "plan": state["plan"]}
        )
        approved = decision is True
        return {
            "status": "approved" if approved else "rejected",
            "reason": "human_approved" if approved else "human_rejected",
            "trace": event("humano", "approved" if approved else "rejected"),
        }

    def implementer(state: State) -> State:
        approved = Plan.model_validate(state["plan"])
        expected = Policy.model_validate(approved.model_dump(exclude={"steps"}))
        policy = provider.propose("implementador", Policy, expected.model_dump())
        if expected != policy:
            return {
                "status": "blocked",
                "reason": "unapproved_policy",
                "trace": event("implementador", "unapproved_policy"),
            }
        emit(work, policy)
        return {"policy": policy.model_dump(), "trace": event("implementador", "code_generated")}

    def tester(state: State) -> State:
        suite = provider.propose("tester", Suite, {"cases": state["spec"]["cases"]})
        policy = Policy.model_validate(state["policy"])
        manifest = emit(work, policy, suite)
        json_file(directory / "manifest.json", manifest)
        json_file(directory / "test-plan.json", suite.model_dump())
        result = run_checks(work, directory / "pytest.log", policy, suite, state["runner"])
        return {
            "passed": result.passed,
            "reason": result.reason,
            "cases": suite.cases,
            "manifest": manifest,
            "trace": event("tester", result.reason),
        }

    def reviewer(state: State) -> State:
        review = provider.propose(
            "revisor",
            Review,
            {
                "passed": state["passed"],
                "cases": state["cases"],
                "manifest": list(state["manifest"]),
            },
        )
        return {
            "review": review.model_dump(),
            "trace": event("revisor", "approved" if review.approved else "rejected"),
        }

    def finish(state: State) -> State:
        result = state.get("status", "failed")
        reason = state.get("reason")
        if result not in {"blocked", "rejected"}:
            result = (
                "ready"
                if state.get("passed") and state.get("review", {}).get("approved")
                else "failed"
            )
            if result == "failed" and state.get("passed"):
                reason = "review_rejected"
        trace = event("supervisor", result)
        report = {
            "run_id": state["run_id"],
            "story": state["story"]["id"],
            "mode": state["mode"],
            "runner": state["runner"],
            "status": result,
            "tests_passed": state.get("passed"),
            "reason": reason,
            "review": state.get("review"),
            "trace": [*state["trace"], *trace],
        }
        json_file(directory / "report.json", report)
        return {"status": result, "reason": reason, "trace": trace}

    graph = StateGraph(State)
    for name, node in {
        "validate": validate,
        "analyst": analyst,
        "planner": planner,
        "approval": approval,
        "implementer": implementer,
        "tester": tester,
        "reviewer": reviewer,
        "finish": finish,
    }.items():
        graph.add_node(name, node)
    graph.add_edge(START, "validate")
    graph.add_conditional_edges(
        "validate",
        lambda state: state.get("status") == "blocked",
        {True: "finish", False: "analyst"},
    )
    graph.add_edge("analyst", "planner")
    graph.add_edge("planner", "approval")
    graph.add_conditional_edges(
        "approval",
        lambda state: state["status"] == "approved",
        {True: "implementer", False: "finish"},
    )
    graph.add_conditional_edges(
        "implementer", lambda state: state["status"] == "blocked", {True: "finish", False: "tester"}
    )
    graph.add_edge("tester", "reviewer")
    graph.add_edge("reviewer", "finish")
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)
