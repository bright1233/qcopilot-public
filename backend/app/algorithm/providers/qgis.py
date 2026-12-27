from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .base import ProviderAlgorithm, ProviderCapability


class QGISProcessProvider:
    """Read-only discovery adapter for the QGIS Processing CLI.

    Discovery is separate from execution: a discovered algorithm is only a
    draft until its ports/parameters are reviewed and a trusted workflow
    handler is bound.  No arbitrary command is accepted from a catalog user.
    """

    name = "qgis"
    _SAFE_ALGORITHM_ID = re.compile(r"^[A-Za-z0-9_.:-]+$")

    def __init__(self, executable: str | Path, *, timeout_seconds: int = 30) -> None:
        self.executable = str(executable)
        self.timeout_seconds = timeout_seconds
        self._last_capability: ProviderCapability | None = None

    def capability(self) -> ProviderCapability:
        if self._last_capability is not None:
            return self._last_capability
        path = Path(self.executable)
        available = path.exists()
        self._last_capability = ProviderCapability(
            self.name,
            available,
            reason=None if available else "qgis_process_not_found",
        )
        return self._last_capability

    def list_algorithms(self, query: str = "") -> list[ProviderAlgorithm]:
        if not self.capability().available:
            return []
        command: list[str] = [self.executable, "list", "--json"]
        # Windows distributions often ship a .bat launcher rather than an
        # executable.  The path is configured by the operator, so invoking it
        # through cmd.exe does not allow catalog input to become a command.
        if self.executable.lower().endswith((".bat", ".cmd")):
            command = ["cmd.exe", "/d", "/c", *command]
        payload = self._run_json(command)
        values: list[dict[str, Any]] = []
        if isinstance(payload, list):
            values = [item for item in payload if isinstance(item, dict)]
        elif isinstance(payload, dict):
            # QGIS 3.x returns {providers: {provider: {algorithms: {id: meta}}}}
            # while test doubles and newer wrappers may return {algorithms: []}.
            algorithms = payload.get("algorithms")
            if isinstance(algorithms, dict):
                values = [
                    {"id": algorithm_id, **metadata}
                    for algorithm_id, metadata in algorithms.items()
                    if isinstance(metadata, dict)
                ]
            elif isinstance(algorithms, list):
                values = [item for item in algorithms if isinstance(item, dict)]
            else:
                for provider_id, provider in (payload.get("providers") or {}).items():
                    if not isinstance(provider, dict):
                        continue
                    provider_algorithms = provider.get("algorithms") or {}
                    if not isinstance(provider_algorithms, dict):
                        continue
                    for algorithm_id, metadata in provider_algorithms.items():
                        if isinstance(metadata, dict):
                            values.append(
                                {
                                    "id": algorithm_id,
                                    **metadata,
                                    "provider": provider_id,
                                    "provider_version": provider.get("version"),
                                }
                            )
        result: list[ProviderAlgorithm] = []
        needle = query.strip().lower()
        for item in values:
            if not isinstance(item, dict):
                continue
            source_id = str(item.get("id") or item.get("name") or "").strip()
            if not source_id:
                continue
            label = str(item.get("name") or source_id)
            description = str(item.get("description") or "")
            if needle and needle not in f"{source_id} {label} {description}".lower():
                continue
            result.append(
                ProviderAlgorithm(
                    source_algorithm_id=source_id,
                    label=label,
                    description=description,
                    provider=self.name,
                    provider_version=str(item.get("provider_version") or item.get("provider") or "")
                    or None,
                    raw_metadata=item,
                )
            )
        self._last_capability = ProviderCapability(self.name, True, version=None)
        return result

    def describe_algorithm(self, source_algorithm_id: str) -> ProviderAlgorithm:
        """Read and normalize one QGIS Processing contract without executing it."""

        source_algorithm_id = source_algorithm_id.strip()
        if not self._SAFE_ALGORITHM_ID.fullmatch(source_algorithm_id):
            raise ValueError("invalid QGIS algorithm id")
        if not self.capability().available:
            raise RuntimeError("QGIS provider is unavailable")
        command: list[str] = [
            self.executable,
            "help",
            source_algorithm_id,
            "--json",
        ]
        if self.executable.lower().endswith((".bat", ".cmd")):
            command = ["cmd.exe", "/d", "/c", *command]
        payload = self._run_json(command)
        if not isinstance(payload, dict) or not payload.get("algorithm_details"):
            raise KeyError(source_algorithm_id)
        details = payload.get("algorithm_details") or {}
        inputs, properties, required = self._normalize_parameters(payload.get("parameters") or {})
        outputs = self._normalize_outputs(payload.get("outputs") or {})
        provider_details = payload.get("provider_details") or {}
        schema: dict[str, Any] = {"type": "object", "properties": properties}
        if required:
            schema["required"] = required
        return ProviderAlgorithm(
            source_algorithm_id=str(details.get("id") or source_algorithm_id),
            label=str(details.get("name") or source_algorithm_id),
            description=str(details.get("short_description") or details.get("description") or ""),
            provider=self.name,
            provider_version=str(payload.get("qgis_version") or "") or None,
            input_ports=inputs,
            output_ports=outputs,
            parameter_schema=schema,
            documentation_url=details.get("help_url"),
            raw_metadata={
                "algorithm_details": details,
                "provider_details": provider_details,
                "parameters": payload.get("parameters") or {},
                "outputs": payload.get("outputs") or {},
                "qgis_version": payload.get("qgis_version"),
                "gdal_version": payload.get("gdal_version"),
                "geos_version": payload.get("geos_version"),
                "proj_version": payload.get("proj_version"),
            },
        )

    @classmethod
    def _normalize_parameters(
        cls, parameters: dict[str, Any]
    ) -> tuple[list[dict[str, Any]], dict[str, Any], list[str]]:
        inputs: list[dict[str, Any]] = []
        properties: dict[str, Any] = {}
        required: list[str] = []
        for name, metadata in parameters.items():
            if not isinstance(metadata, dict) or metadata.get("is_destination"):
                continue
            type_id = str(
                (metadata.get("type") or {}).get("id")
                or (metadata.get("raw_definition") or {}).get("parameter_type")
                or "string"
            ).lower()
            port_type = cls._input_port_type(type_id)
            optional = bool(metadata.get("optional", False))
            if port_type:
                inputs.append(
                    {
                        "name": str(name),
                        "data_type": port_type,
                        "required": not optional,
                        "description": str(metadata.get("description") or ""),
                    }
                )
                continue
            properties[str(name)] = cls._parameter_property(metadata, type_id)
            if not optional and metadata.get("default_value") is None:
                required.append(str(name))
        return inputs, properties, required

    @staticmethod
    def _input_port_type(type_id: str) -> str | None:
        if type_id in {"source", "vector", "vectorlayer", "featuresource"}:
            return "AnyVector"
        if type_id in {"raster", "rasterlayer"}:
            return "AnyRaster"
        if type_id in {"multiplelayers", "layerlist"}:
            return "Artifact"
        return None

    @staticmethod
    def _parameter_property(metadata: dict[str, Any], type_id: str) -> dict[str, Any]:
        raw = metadata.get("raw_definition") or {}
        description = str(metadata.get("description") or "")
        default = metadata.get("default_value")
        if type_id in {"boolean", "bool"}:
            result: dict[str, Any] = {"type": "boolean"}
        elif type_id in {"number", "distance", "scale"}:
            result = {"type": "number"}
        elif type_id in {"enum"}:
            options = metadata.get("available_options") or {}
            values = [int(value) for value in options if str(value).isdigit()]
            result = {"type": "integer", "enum": values} if values else {"type": "integer"}
            if options:
                result["x-enum-labels"] = [str(value) for value in options.values()]
        else:
            result = {"type": "string"}
        if description:
            result["description"] = description
        if default is not None:
            result["default"] = default
        for source, target in (("min", "minimum"), ("max", "maximum")):
            value = raw.get(source)
            if isinstance(value, (int, float)) and abs(float(value)) < 1e100:
                result[target] = value
        return result

    @staticmethod
    def _normalize_outputs(outputs: dict[str, Any]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for name, metadata in outputs.items():
            if not isinstance(metadata, dict):
                continue
            type_name = str(metadata.get("type") or "").lower()
            if "vector" in type_name:
                data_type = "AnyVector"
            elif "raster" in type_name:
                data_type = "AnyRaster"
            elif "table" in type_name:
                data_type = "Table"
            elif "number" in type_name:
                data_type = "Number"
            else:
                data_type = "Artifact"
            result.append(
                {
                    "name": str(name),
                    "data_type": data_type,
                    "required": False,
                    "description": str(metadata.get("description") or ""),
                }
            )
        return result

    def _run_json(self, command: Sequence[str]) -> Any:
        try:
            completed = subprocess.run(
                list(command),
                check=True,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                shell=False,
            )
            raw = completed.stdout.strip()
            # Some QGIS builds print a deprecation warning before JSON.
            starts = [index for index in (raw.find("{"), raw.find("[")) if index >= 0]
            return json.loads(raw[min(starts) :] if starts else raw)
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
            self._last_capability = ProviderCapability(
                self.name,
                False,
                reason=f"qgis_discovery_failed:{type(exc).__name__}",
            )
            return []
