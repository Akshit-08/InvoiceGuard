"""Private transport. No user access tokens or database configuration."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from .processing import ExtractionV1

MAX_BODY = 40 * 1024 * 1024


class WorkerConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    organization_id: UUID
    worker_id: UUID
    token: SecretStr = Field(min_length=40, max_length=128)


class Lease(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_id: UUID
    attempt: int = Field(ge=1)
    lease_id: UUID
    digest: str = Field(pattern="^[a-f0-9]{64}$")


class Failed(Lease):
    reason: Literal["SOURCE", "DECODE", "INVALID_RESULT", "TIMEOUT", "TRANSIENT"]
    retry_after: int = Field(default=0, ge=0, le=2147483647)


class Artifact(BaseModel):
    model_config = ConfigDict(extra="forbid")
    extraction: ExtractionV1
    previews: list[str] = Field(min_length=1, max_length=10)


class Completed(Lease):
    result: Artifact
