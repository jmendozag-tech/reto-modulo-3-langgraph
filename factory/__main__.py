"""Inicia, reanuda o consulta un flujo usando SQLite entre invocaciones."""

import argparse
import json
import os
import re
import sys
from pathlib import Path
from uuid import uuid4

from anthropic import APIError
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from langsmith import tracing_context

from factory.graph import build_graph
from factory.providers import AnthropicProvider, FixtureProvider
from factory.security import audit, read_story

RUN_ID = re.compile(r"[0-9a-f]{32}")


def cli() -> argparse.ArgumentParser:
    """Define los únicos argumentos y acciones de la fábrica."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("salidas"))
    sub = parser.add_subparsers(dest="action", required=True)
    start = sub.add_parser("start", help="Valida la historia y prepara un plan")
    start.add_argument("story", type=Path)
    start.add_argument("--provider", choices=("fixture", "anthropic"), default="fixture")
    start.add_argument("--runner", choices=("local", "docker"), default="local")
    resume = sub.add_parser("resume", help="Continúa el mismo hilo con una decisión explícita")
    resume.add_argument("run_id")
    resume.add_argument("decision", choices=("approve", "reject"))
    status = sub.add_parser("status", help="Consulta una ejecución")
    status.add_argument("run_id")
    return parser


def provider_for(mode: str, runner: str):
    """Exige configuración explícita y runner aislado para la variante conectada."""
    if mode == "anthropic":
        if runner != "docker":
            raise ValueError("El proveedor real requiere --runner docker")
        if not os.getenv("ANTHROPIC_MODEL") or not os.getenv("ANTHROPIC_API_KEY"):
            raise ValueError("Configura ANTHROPIC_MODEL y ANTHROPIC_API_KEY")
        return AnthropicProvider(os.environ["ANTHROPIC_MODEL"])
    return FixtureProvider()


def main(argv: list[str] | None = None) -> int:
    """Conserva las pausas, muestra solo datos de la tarea y falla de forma explícita."""
    args = cli().parse_args(argv)
    out = args.out.absolute()
    run_id = uuid4().hex if args.action == "start" else args.run_id
    if not RUN_ID.fullmatch(run_id):
        print("ID de ejecución inválido", file=sys.stderr)
        return 2
    directory = out / run_id
    database = out / "checkpoints.sqlite"
    config = {"configurable": {"thread_id": run_id}, "recursion_limit": 16}
    try:
        if any(p.is_symlink() for p in (directory, out, database)):
            raise ValueError("Usa un directorio sin enlaces simbólicos")
        if args.action == "start":
            story = read_story(args.story)
            provider = provider_for(args.provider, args.runner)
            directory.mkdir(parents=True, exist_ok=False)
            payload = {
                "story": story.model_dump(),
                "run_id": run_id,
                "mode": args.provider,
                "runner": args.runner,
            }
        elif not directory.is_dir() or not database.is_file():
            raise ValueError("No se encontró la ejecución")

        with SqliteSaver.from_conn_string(str(database)) as saver, tracing_context(enabled=False):
            if args.action == "start":
                result = build_graph(provider, directory, saver).invoke(payload, config)
            else:
                graph = build_graph(FixtureProvider(), directory, saver)
                snapshot = graph.get_state(config)
                result = snapshot.values
                if args.action == "resume":
                    if not snapshot.interrupts:
                        raise ValueError("La ejecución no está esperando aprobación")
                    if args.decision == "approve":
                        graph = build_graph(
                            provider_for(result["mode"], result["runner"]), directory, saver
                        )
                    result = graph.invoke(Command(resume=args.decision == "approve"), config)
        summary = {
            "run_id": run_id,
            "status": result.get("status"),
            "reason": result.get("reason"),
            "plan": result.get("plan"),
            "tests_passed": result.get("passed"),
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 1 if result.get("status") in {"failed", "blocked"} else 0
    except (ValueError, OSError, APIError) as error:
        if directory.is_dir() and not directory.is_symlink():
            audit(directory / "audit.jsonl", "supervisor", "execution_error")
        print(f"Ejecución detenida ({type(error).__name__}). ID: {run_id}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
