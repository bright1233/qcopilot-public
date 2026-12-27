from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.workflow.artifacts import ArtifactStore


class GISDependencyUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class GDALAdapter:
    """Optional Python GDAL boundary; never shells out to gdal_translate/gdalwarp."""

    artifact_store: ArtifactStore | None = None

    @property
    def available(self) -> bool:
        try:
            import osgeo  # noqa: F401
        except ImportError:
            return False
        return True

    def require(self) -> Any:
        try:
            from osgeo import gdal
        except ImportError as exc:
            raise GISDependencyUnavailable(
                "GDAL Python bindings (osgeo) are not installed"
            ) from exc
        return gdal

    def translate(
        self, source_artifact_id: str, *, project_id: str, destination_format: str
    ) -> str:
        self.require()
        if destination_format not in {"GTiff", "GPKG", "GeoJSON"}:
            raise ValueError("GDAL destination format is not allowlisted")
        raise GISDependencyUnavailable(
            "GDAL translation requires a managed dataset adapter; direct filesystem paths "
            "are not accepted"
        )

    def warp(self, source_artifact_id: str, *, project_id: str, target_crs: str) -> str:
        self.require()
        if not target_crs:
            raise ValueError("target_crs is required")
        raise GISDependencyUnavailable(
            "GDAL warp is reserved for the isolated GDAL worker and is not available in "
            "this process"
        )


class QGISProcessingAdapter:
    """Optional PyQGIS Processing boundary initialized once per worker process."""

    ALLOWED_ALGORITHMS = {
        "native:buffer",
        "native:clip",
        "native:intersection",
        "native:reprojectlayer",
        "native:fixgeometries",
    }

    def __init__(self) -> None:
        self._initialized = False
        self._qgis: Any = None

    @property
    def available(self) -> bool:
        try:
            import qgis  # noqa: F401
        except ImportError:
            return False
        return True

    def initialize(self) -> None:
        if self._initialized:
            return
        try:
            from qgis.core import QgsApplication
        except ImportError as exc:
            raise GISDependencyUnavailable("PyQGIS Runtime is not installed") from exc
        self._qgis = QgsApplication([], False)
        self._qgis.initQgis()
        self._initialized = True

    def run(self, algorithm: str, params: dict[str, Any]) -> dict[str, Any]:
        if algorithm not in self.ALLOWED_ALGORITHMS:
            raise ValueError("QGIS algorithm is not allowlisted")
        self.initialize()
        try:
            import processing
        except ImportError as exc:
            raise GISDependencyUnavailable("QGIS Processing provider is not available") from exc
        return processing.run(algorithm, params)

    def shutdown(self) -> None:
        if self._qgis is not None:
            self._qgis.exitQgis()
            self._qgis = None
        self._initialized = False
