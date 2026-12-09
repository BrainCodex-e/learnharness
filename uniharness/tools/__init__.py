"""Tool registry. Each tool = JSON schema the model sees + a Python function that runs it."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from ..config import Config
    from ..session import Session
    from ..skills import Skill
    from .learner import LearnerModel
    from .materials import Materials


@dataclass
class ToolResult:
    content: Any  # str, or a list of Anthropic content blocks (text/image)
    is_error: bool = False
    summary: str = ""  # one line for the UI chip
    images: list[str] = field(default_factory=list)  # URLs the UI can show
    state_changed: bool = False  # plan/course/parking lot changed -> UI refresh


@dataclass
class ToolContext:
    cfg: "Config"
    session: "Session"
    learner: "LearnerModel"
    materials: "Materials"
    skills: dict[str, "Skill"]


@dataclass
class Tool:
    name: str
    description: str
    schema: dict
    fn: Callable[[dict, ToolContext], ToolResult]
    label: str = ""  # short UI label, e.g. "Checking with Python"
    secret: bool = False  # hide inputs in the UI (e.g. committed practice answers)

    def spec(self) -> dict:
        return {"name": self.name, "description": self.description, "input_schema": self.schema}


def obj(properties: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": properties, "required": required or []}


def all_tools() -> list[Tool]:
    from . import learner, materials, python_exec, session_tools

    return [
        *python_exec.TOOLS,
        *materials.TOOLS,
        *learner.TOOLS,
        *session_tools.TOOLS,
    ]
