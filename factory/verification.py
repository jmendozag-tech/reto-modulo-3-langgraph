"""Emite y verifica código desde plantillas controladas en un directorio dedicado."""

import json
import os
import shutil
import subprocess  # nosec B404
import sys
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Literal
from uuid import uuid4

from factory.contracts import Policy, Suite

ROOT = Path(__file__).resolve().parents[1]
TRUSTED_FILES = tuple(f"authapp/{name}.py" for name in ("__init__", "api", "security", "store"))
CHECKS = "tests/auth/test_auth.py"
MATRIX = "tests/auth/test_generated_plan.py"
IMAGE = "m3-auth-check:local"
Runner = Literal["local", "docker"]


@dataclass(frozen=True)
class Verification:
    """Resultado binario y motivo fijo de la compuerta de pruebas."""

    passed: bool
    reason: str


def json_file(path: Path, data) -> None:
    """Guarda un artefacto estructurado con escritura atómica."""
    temp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def policy_source(policy: Policy) -> str:
    """Forma código Python solo con enteros validados y nombres predefinidos."""
    values = (
        ("MIN_PASSWORD", policy.min_password),
        ("TOKEN_TTL", policy.token_ttl),
        ("IP_LIMIT", policy.ip_limit),
        ("ACCOUNT_LIMIT", policy.account_limit),
        ("WINDOW_SECONDS", policy.window_seconds),
    )
    return '"""Política generada a partir del plan aprobado."""\n\n' + "".join(
        f"{name} = {value:d}\n" for name, value in values
    )


def files_to_verify(policy: Policy, suite: Suite | None = None) -> dict[str, bytes]:
    """Construye los bytes previstos, incluidos ensayos independientes del modelo."""
    result = {name: (ROOT / name).read_bytes() for name in TRUSTED_FILES}
    result["authapp/policy.py"] = policy_source(policy).encode()
    if suite is not None:
        result["README.md"] = (
            "# API de autenticación generada\n\n"
            "Desde esta carpeta y con las dependencias del proyecto instaladas, define "
            "`M3_JWT_SECRET` con una clave aleatoria de al menos 32 bytes.\n\n"
            "```text\npython -m uvicorn authapp.api:from_env --factory --host 127.0.0.1\n"
            "python -m pytest tests/auth --cov=authapp --cov-fail-under=81\n```\n\n"
            "Usa `/docs` para registrar una cuenta, iniciar sesión con JWT, consultar el "
            "perfil y revocar la sesión.\n\n"
            f"La política del plan exige {policy.min_password} caracteres como mínimo, "
            f"JWT de {policy.token_ttl} segundos y límites de {policy.ip_limit} por IP y "
            f"{policy.account_limit} por cuenta por ventana de {policy.window_seconds} "
            "segundos.\n\n"
            f"Casos de aceptación: {', '.join(suite.cases)}.\n"
        ).encode()
        result[CHECKS] = (ROOT / CHECKS).read_bytes()
        result[MATRIX] = (
            '"""Matriz generada por el agente tester."""\n\n'
            "import pytest\nfrom test_auth import EXERCISES\n\n"
            f"@pytest.mark.parametrize('case', {tuple(suite.cases)!r})\n"
            "def test_agente_cubre_criterio(case, tmp_path):\n    EXERCISES[case](tmp_path)\n"
        ).encode()
    return result


def emit(directory: Path, policy: Policy, suite: Suite | None = None) -> dict[str, str]:
    """Escribe solo rutas fijas y devuelve sus SHA-256."""
    directory.mkdir(exist_ok=True)
    manifest = {}
    for name, content in files_to_verify(policy, suite).items():
        target = directory / name
        if any(p.is_symlink() for p in (target, target.parent, target.parent.parent, directory)):
            raise ValueError("No se permiten enlaces en el área de salida")
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
        temp.write_bytes(content)
        temp.replace(target)
        manifest[name] = sha256(content).hexdigest()
    return manifest


def integrity_ok(directory: Path, expected: dict[str, bytes]) -> bool:
    """Exige contenido exacto, sin enlaces ni archivos inesperados."""
    actual = set()
    for path in directory.rglob("*"):
        if path.is_symlink():
            return False
        if path.is_file():
            name = path.relative_to(directory).as_posix()
            if name not in expected or path.read_bytes() != expected[name]:
                return False
            actual.add(name)
    return actual == set(expected)


TEST_ARGS = [
    "-m",
    "pytest",
    "-q",
    "-p",
    "no:cacheprovider",
    "-p",
    "pytest_cov",
    "tests/auth",
    "--cov=authapp",
    "--cov-report=term-missing",
    "--cov-fail-under=81",
]


def docker_command(docker: str, directory: Path, name: str) -> list[str]:
    """Construye el sandbox sin red, sin credenciales heredadas ni privilegios."""
    return [
        docker,
        "run",
        "--rm",
        "--name",
        name,
        "--network=none",
        "--pull=never",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges=true",
        "--user=10001:10001",
        "--pids-limit=64",
        "--memory=512m",
        "--cpus=1",
        "--tmpfs=/tmp:rw,noexec,nosuid,size=64m",
        "--workdir=/work",
        f"--mount=type=bind,source={directory.resolve()},target=/work,readonly",
        "--env=HOME=/tmp",
        "--env=PYTHONDONTWRITEBYTECODE=1",
        "--env=PYTEST_DISABLE_PLUGIN_AUTOLOAD=1",
        "--env=COVERAGE_FILE=/tmp/.coverage",
        "--entrypoint=python",
        IMAGE,
        *TEST_ARGS,
    ]


def run_checks(
    directory: Path, log: Path, policy: Policy, suite: Suite, runner: Runner
) -> Verification:
    """Rechaza artefactos alterados y usa únicamente un comando fijo de pruebas."""
    if not integrity_ok(directory, files_to_verify(policy, suite)):
        return Verification(False, "integrity_check_failed")
    selected = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "PATH",
            "SYSTEMROOT",
            "WINDIR",
            "TEMP",
            "TMP",
            "TMPDIR",
            "LANG",
            "LC_ALL",
            "USERPROFILE",
            "HOME",
            "PROGRAMDATA",
            "APPDATA",
            "LOCALAPPDATA",
        }
    }
    selected.update(
        PYTHONDONTWRITEBYTECODE="1",
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        COVERAGE_FILE=str(log.parent / ".coverage"),
    )
    name = f"m3-auth-{uuid4().hex}"
    docker = shutil.which("docker") if runner == "docker" else None
    if runner == "docker" and not docker:
        return Verification(False, "docker_unavailable")
    args = docker_command(docker, directory, name) if docker else [sys.executable, *TEST_ARGS]
    with log.open("wb") as stream:
        try:
            # Los argumentos proceden del comando fijo, sin shell.
            process = subprocess.run(  # noqa: S603 - ejecutable y argumentos controlados
                args,
                cwd=directory,
                stdin=subprocess.DEVNULL,
                stdout=stream,
                stderr=subprocess.STDOUT,
                env=selected,
                timeout=90,
                check=False,
            )  # nosec B603
        except subprocess.TimeoutExpired:
            if docker:
                subprocess.run(  # noqa: S603 - identifica solo el contenedor efímero propio
                    [docker, "rm", "-f", name],
                    env=selected,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                    check=False,
                )  # nosec B603
            return Verification(False, "timeout")
    return Verification(
        process.returncode == 0, "tests_ok" if process.returncode == 0 else "tests_failed"
    )
