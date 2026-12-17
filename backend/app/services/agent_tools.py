import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError


class ToolExecutionError(ValueError):
    """A safe, user-visible failure from an allowlisted tool."""


class AgentToolControl(RuntimeError):
    """A registered tool may suspend an execution and hand control to the runtime."""


@dataclass(frozen=True)
class ToolResult:
    name: str
    status: str
    arguments_sha256: str
    data: dict[str, Any]

    def as_gemini_response(self) -> dict[str, Any]:
        return {"status": self.status, **self.data}


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    arguments_model: type[BaseModel]
    handler: Callable[[BaseModel], dict[str, Any]]

    def declaration(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
        }


class AgentToolRegistry:
    """Small allowlist for schema-validated Gemini tools."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._tools:
            raise ValueError(f"Tool already registered: {spec.name}")
        self._tools[spec.name] = spec

    def declarations(self) -> list[dict[str, Any]]:
        return [spec.declaration() for spec in self._tools.values()]

    def execute(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        arguments_sha256 = hashlib.sha256(
            json.dumps(arguments, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        spec = self._tools.get(name)
        if spec is None:
            return ToolResult(
                name=name,
                status="rejected",
                arguments_sha256=arguments_sha256,
                data={"error": "TOOL_NOT_ALLOWED", "message": "This tool is not available."},
            )
        try:
            parsed = spec.arguments_model.model_validate(arguments)
            result = spec.handler(parsed)
        except AgentToolControl:
            raise
        except (ValidationError, ValueError, TypeError) as exc:
            return ToolResult(
                name=name,
                status="rejected",
                arguments_sha256=arguments_sha256,
                data={"error": "INVALID_TOOL_ARGUMENT", "message": str(exc)[:300]},
            )
        except Exception as exc:
            return ToolResult(
                name=name,
                status="failed",
                arguments_sha256=arguments_sha256,
                data={
                    "error": "TOOL_EXECUTION_FAILED",
                    "message": "The requested tool could not complete safely.",
                    "failure_type": type(exc).__name__,
                },
            )
        return ToolResult(
            name=name,
            status="completed",
            arguments_sha256=arguments_sha256,
            data=result,
        )
