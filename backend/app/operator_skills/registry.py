from __future__ import annotations

import builtins
from collections.abc import Iterable

from jsonschema import Draft202012Validator

from app.operator_skills.catalog import build_operator_definitions, build_skill_definitions
from app.operator_skills.schemas import OperatorDefinition, SkillDefinition


class OperatorNotFoundError(KeyError):
    pass


class OperatorInputError(ValueError):
    def __init__(self, operator_id: str, errors: list[dict]) -> None:
        self.operator_id = operator_id
        self.errors = errors
        super().__init__(f"operator input is invalid: {operator_id}")


class OperatorRegistry:
    def __init__(self, definitions: Iterable[OperatorDefinition] = ()) -> None:
        self._operators: dict[str, OperatorDefinition] = {}
        self._mcp_names: set[str] = set()
        for definition in definitions:
            self.register(definition)

    def register(self, definition: OperatorDefinition) -> None:
        if definition.id in self._operators:
            raise ValueError(f"operator already registered: {definition.id}")
        if definition.mcp_name in self._mcp_names:
            raise ValueError(f"MCP tool name already registered: {definition.mcp_name}")
        Draft202012Validator.check_schema(definition.input_schema)
        Draft202012Validator.check_schema(definition.output_schema)
        properties = set(definition.input_schema.get("properties", {}))
        binding_fields = set(definition.input_bindings)
        if not binding_fields.issubset(properties):
            raise ValueError(
                f"operator input bindings are absent from schema: "
                f"{sorted(binding_fields - properties)}"
            )
        if not set(definition.parameter_names).issubset(properties):
            raise ValueError(
                f"operator parameters are absent from schema: "
                f"{sorted(set(definition.parameter_names) - properties)}"
            )
        self._operators[definition.id] = definition
        self._mcp_names.add(definition.mcp_name)

    def get(self, operator_id: str) -> OperatorDefinition:
        try:
            return self._operators[operator_id]
        except KeyError as exc:
            raise OperatorNotFoundError(f"operator not found: {operator_id}") from exc

    def list(
        self, *, category: str | None = None, enabled_only: bool = True
    ) -> list[OperatorDefinition]:
        values = list(self._operators.values())
        if category:
            values = [item for item in values if item.category == category]
        if enabled_only:
            values = [item for item in values if item.enabled]
        return sorted(values, key=lambda item: item.id)

    def categories(self) -> builtins.list[str]:
        return sorted({item.category for item in self._operators.values()})

    def validate_input(self, operator_id: str, parameters: dict) -> dict:
        definition = self.get(operator_id)
        errors = sorted(
            Draft202012Validator(definition.input_schema).iter_errors(parameters),
            key=lambda item: list(item.path),
        )
        if errors:
            raise OperatorInputError(
                operator_id,
                [
                    {
                        "path": ".".join(str(part) for part in item.path),
                        "message": item.message,
                        "validator": item.validator,
                    }
                    for item in errors
                ],
            )
        return dict(parameters)


class SkillRegistry:
    def __init__(self, definitions: Iterable[SkillDefinition] = ()) -> None:
        self._skills: dict[str, SkillDefinition] = {}
        for definition in definitions:
            if definition.id in self._skills:
                raise ValueError(f"skill already registered: {definition.id}")
            self._skills[definition.id] = definition

    def get(self, skill_id: str) -> SkillDefinition:
        try:
            return self._skills[skill_id]
        except KeyError as exc:
            raise KeyError(f"skill not found: {skill_id}") from exc

    def list(self, *, enabled_only: bool = True) -> builtins.list[SkillDefinition]:
        values = list(self._skills.values())
        if enabled_only:
            values = [item for item in values if item.enabled]
        return sorted(values, key=lambda item: (-item.priority, item.id))


operator_registry = OperatorRegistry(build_operator_definitions())
skill_registry = SkillRegistry(build_skill_definitions())
