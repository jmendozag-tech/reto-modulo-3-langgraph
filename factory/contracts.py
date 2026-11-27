"""Contratos intercambiados entre nodos y entre el modelo y la aplicación."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Case = Literal["login", "revocation", "invalid_input", "expired_token", "throttle", "audit"]
CASES = ("login", "revocation", "invalid_input", "expired_token", "throttle", "audit")


class Contract(BaseModel):
    """Rechaza campos desconocidos y coerciones silenciosas."""

    model_config = ConfigDict(extra="forbid", strict=True)


class Story(Contract):
    """Una solicitud acotada al producto de autenticación."""

    id: str = Field(pattern=r"^HU-[0-9]{2,4}$")
    feature: Literal["secure_auth"]
    description: str = Field(min_length=15, max_length=480)


class Suite(Contract):
    """Exige trazabilidad de todos los escenarios obligatorios."""

    cases: list[Case] = Field(min_length=len(CASES), max_length=len(CASES))

    @model_validator(mode="after")
    def covers_all(self):
        if set(self.cases) != set(CASES):
            raise ValueError("La suite debe cubrir cada escenario exactamente una vez")
        return self


class Spec(Suite):
    """Especificación comprobable creada por el agente de análisis."""

    summary: str = Field(min_length=12, max_length=240)


class Policy(Contract):
    """Únicos cambios que el agente puede parametrizar en el código generado."""

    min_password: int = Field(ge=12, le=24)
    token_ttl: int = Field(ge=60, le=900)
    ip_limit: int = Field(ge=5, le=12)
    account_limit: int = Field(ge=3, le=8)
    window_seconds: int = Field(ge=60, le=300)

    @model_validator(mode="after")
    def account_within_ip(self):
        if self.account_limit > self.ip_limit:
            raise ValueError("El límite por cuenta debe ser menor o igual al límite por IP")
        return self


class Plan(Policy):
    """Alcance, secuencia operativa y política sometida a aprobación."""

    steps: list[str] = Field(min_length=3, max_length=5)

    @model_validator(mode="after")
    def bounded_steps(self):
        if any(not 8 <= len(x) <= 120 for x in self.steps):
            raise ValueError("Los pasos deben ser breves y verificables")
        return self


class Review(Contract):
    """Dictamen adicional del revisor. La compuerta técnica sigue siendo obligatoria."""

    approved: bool
    reason: str = Field(min_length=8, max_length=240)
