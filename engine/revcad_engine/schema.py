"""RevCAD data contracts: Issue, PartSpec, LLMResponse, State.

These models are the single source of truth for the JSON standard
described in docs/contract.md.
"""
from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

REVCAD_VERSION = "1.0"
SPEC_VERSION = "1.0"


class Issue(BaseModel):
    code: str
    severity: Literal["error", "warning"] = "error"
    param: str | None = None
    text: str


class PartSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    spec_version: Literal["1.0"] = "1.0"
    template: str
    units: Literal["mm"] = "mm"
    params: dict[str, Any] = Field(default_factory=dict)
    assumptions: list[str] = Field(default_factory=list)

    @field_validator("template")
    @classmethod
    def _template_nonempty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("template must be non-empty")
        return v.strip()

    @field_validator("params")
    @classmethod
    def _scalar_params(cls, v: dict[str, Any]) -> dict[str, Any]:
        for key, val in v.items():
            if not isinstance(key, str) or not key:
                raise ValueError("param names must be non-empty strings")
            if isinstance(val, bool):
                continue
            if isinstance(val, (int, float)):
                if not math.isfinite(float(val)):
                    raise ValueError(f"param {key!r} is not finite")
                continue
            raise ValueError(
                f"param {key!r} must be a number or boolean, got {type(val).__name__}"
            )
        return v


class LLMResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revcad: Literal["1.0"] = "1.0"
    action: Literal["ask", "build", "revise", "research"]
    message: str
    template: str | None = None
    spec: PartSpec | None = None
    query: str | None = None

    @field_validator("template")
    @classmethod
    def _template_clean(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        return v or None

    @field_validator("query")
    @classmethod
    def _query_clean(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        return v or None

    @model_validator(mode="after")
    def _check_action(self) -> "LLMResponse":
        if not self.message.strip():
            raise ValueError("message must be non-empty")
        if self.action == "ask" and self.spec is not None:
            raise ValueError("spec must be null when action=ask")
        if self.action in ("build", "revise") and self.spec is None:
            raise ValueError("spec is required when action=build|revise")
        if self.action == "research":
            if self.spec is not None:
                raise ValueError("spec must be null when action=research")
            if not self.query:
                raise ValueError("query is required when action=research")
        elif self.query is not None:
            raise ValueError("query is only allowed for action=research")
        return self


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    text: str


class Artifacts(BaseModel):
    step: str | None = None
    stl: str | None = None


class ScanReport(BaseModel):
    """Summary of an iPhone LiDAR / photogrammetry scan (triangle mesh).

    A scan is a measurement source, never the output geometry: the engine
    still builds a parametric B-rep part from a template.
    """

    file: str
    format: str
    vertices: int
    faces: int
    watertight: bool
    unit_assumed: Literal["mm", "cm", "m"]
    scale_applied: float
    dims_sorted_mm: list[float]
    bbox_mm: dict[str, float]
    volume_cm3: float | None = None
    area_cm2: float | None = None
    notes: list[str] = Field(default_factory=list)


class PhotoReference(BaseModel):
    type: str  # coin1|coin2|coin5|coin10|card|a4|coin|unknown
    found: bool
    known_mm: float | None = None
    size_px: float | None = None


class PhotoObject(BaseModel):
    found: bool
    dims_mm: list[float] | None = None  # [longer, shorter]
    angle_deg: float | None = None
    width_px: float | None = None
    height_px: float | None = None


class PhotoReport(BaseModel):
    """Rough measurements from a single photo with a scale reference.

    A candidate source for the interview (perspective error ~5-10%); exact
    dimensions still come from calipers.
    """

    file: str
    width_px: int
    height_px: int
    reference: PhotoReference
    mm_per_px: float | None = None
    object: PhotoObject
    notes: list[str] = Field(default_factory=list)


class DrawingReport(BaseModel):
    """Vision-LLM reading of a technical drawing (чертёж): dimensions and template guess."""

    file: str
    width_px: int | None = None
    height_px: int | None = None
    analyzed: bool = False
    backend: str | None = None
    model: str | None = None
    template: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    found_dimensions: list[str] = Field(default_factory=list)
    summary: str = ""
    unclear: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class State(BaseModel):
    revcad: str = REVCAD_VERSION
    session_id: str
    status: Literal["asking", "model_ready", "error"] = "asking"
    messages: list[ChatMessage] = Field(default_factory=list)
    question: str | None = None
    template: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    missing: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    spec: PartSpec | None = None
    scan: ScanReport | None = None
    photo: PhotoReport | None = None
    drawing: DrawingReport | None = None
    artifacts: Artifacts | None = None
    checks: list[Issue] = Field(default_factory=list)
    volume_cm3: float | None = None
    mass_g: float | None = None
    error: str | None = None
