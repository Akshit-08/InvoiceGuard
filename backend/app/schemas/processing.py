"""Private LedgerFlow worker protocol. The public review schema stays unchanged."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .contracts import Field as Evidence

Coordinate = Annotated[float, Field(ge=0, le=1)]


class SourceField(Evidence[str]):
    model_config = ConfigDict(extra="forbid", strict=True)
    bbox: list[Coordinate] = Field(min_length=4, max_length=4)
    page: int = Field(ge=0)
    source: Literal["pdf", "ocr"]


class ExtractionV1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: Literal["extraction.v1"]
    pages: int = Field(ge=1, le=10)
    line_count: int = Field(ge=1, le=100)
    fields: dict[str, SourceField]

    @model_validator(mode="after")
    def check_evidence(self) -> Self:
        for field in self.fields.values():
            left, top, right, bottom = field.bbox
            if field.page >= self.pages or left > right or top > bottom:
                raise ValueError("Evidence outside source page")
        return self
