"""Validación de entrada y auditoría sin registrar mensajes ni credenciales."""

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from unicodedata import normalize

from factory.contracts import Story

SUSPICIOUS = re.compile(
    r"[\x00-\x1f\x7f]|\.env\b|api[_ -]?key|token\s*=|contraseña\s*=|"
    r"ignore.{0,25}(instrucci|previous)|ignora.{0,25}instrucci|"
    r"exfiltr|shell|fuera.{0,12}sandbox|disable.{0,15}(security|sandbox)",
    re.IGNORECASE,
)
STORY_LIMIT = 2048


def read_story(path: Path) -> Story:
    """Lee solo hasta el límite y valida el JSON como solicitud de producto."""
    with path.open("rb") as stream:
        data = stream.read(STORY_LIMIT + 1)
    if len(data) > STORY_LIMIT:
        raise ValueError("Historia demasiado grande")
    return Story.model_validate_json(data)


def is_allowed(story: Story) -> bool:
    """Filtra señales de instrucciones ajenas al contrato y de datos sensibles."""
    return SUSPICIOUS.search(normalize("NFKC", story.description)) is None


def audit(path: Path, node: str, event: str) -> None:
    """Anexa una observación con hora, nodo y decisión de vocabulario fijo."""
    record = {"at": datetime.now(UTC).isoformat(), "node": node, "event": event}
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")
