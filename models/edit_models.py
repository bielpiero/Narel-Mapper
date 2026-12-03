"""Compact, typed edit proposals: the LLM never owns the authoritative map."""
from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field

OperationType = Literal[
    "set_global", "add_room", "resize_room", "move_room", "remove_room",
    "add_object", "move_object", "resize_object", "place_object", "remove_object",
    "add_connection", "remove_connection", "defer_room", "resolve_room", "report",
]
AnchorType = Literal[
    "center", "north", "south", "east", "west",
    "northeast", "northwest", "southeast", "southwest",
]


class EditOperation(BaseModel):
    """One localized operation; unused fields remain null (not arbitrary defaults)."""
    op: OperationType
    entity_id: str | None = None
    room: str | None = None
    parent: str | None = None
    reference: str | None = None
    direction: Literal["north", "south", "east", "west"] | None = None
    gap: float | None = None
    x: float | None = None
    y: float | None = None
    dx: float | None = None
    dy: float | None = None
    width: float | None = None
    height: float | None = None
    anchor: AnchorType | None = None
    margin_x: float | None = None
    margin_y: float | None = None
    keep_center: bool | None = None
    object_class: str | None = None
    traversable: bool | None = None
    shape: Literal["rectangle", "circle"] | None = None
    orientation: float | None = None
    destination: str | None = None
    connection_type: Literal["door", "hallway", "arch", "opening"] | None = None


class EditPlan(BaseModel):
    """The model expresses *intended changes only*, never a full SemanticMap."""
    agent_response: str = Field(description="Brief factual response, without declaring success before validation.")
    operations: list[EditOperation] = Field(default_factory=list)
    unresolved: list[str] = Field(default_factory=list, description="Information requiring user clarification.")
