"""Chart and map-image composition from already-resolved report sources."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, model_validator

from app.reporting.domain import DomainModel, SourceRef
from app.reporting.registries import RegisteredArtifact
from app.workflow.artifacts import ArtifactStore


class ChartRequest(DomainModel):
    chart_key: str = Field(min_length=1)
    title: str = ""
    chart_type: Literal["bar", "line", "pie"] = "bar"
    project_id: str = Field(min_length=1)
    report_run_id: str = Field(min_length=1)
    x_field: str = Field(min_length=1)
    y_field: str = Field(min_length=1)
    rows: list[dict[str, Any]] = Field(min_length=1)
    source_ref: SourceRef
    width: float = Field(default=8, gt=0, le=30)
    height: float = Field(default=4.5, gt=0, le=30)
    dpi: int = Field(default=150, ge=72, le=600)

    @model_validator(mode="after")
    def validate_source(self) -> ChartRequest:
        if self.source_ref.source_type not in {
            "data_query",
            "report_table",
            "workflow_artifact",
            "manual_user_input",
        }:
            raise ValueError("chart source must be a controlled query/workflow/manual source")
        return self


class MapFigureRequest(DomainModel):
    figure_key: str = Field(min_length=1)
    title: str = ""
    project_id: str = Field(min_length=1)
    report_run_id: str = Field(min_length=1)
    source_artifact: RegisteredArtifact
    overlay_artifacts: list[RegisteredArtifact] = Field(default_factory=list)
    show_north_arrow: bool = False
    header_height: int = Field(default=64, ge=0, le=400)


class CompositionResult(DomainModel):
    status: Literal["resolved", "missing", "failed"]
    artifact: RegisteredArtifact | None = None
    input_source_ref: SourceRef | None = None
    message: str = ""


class ChartComposer:
    """Create a real image artifact from explicit rows; never add missing rows."""

    def __init__(self, artifact_store: ArtifactStore) -> None:
        self.artifact_store = artifact_store

    def compose(self, request: ChartRequest) -> CompositionResult:
        values: list[tuple[Any, float]] = []
        for row in request.rows:
            if request.x_field not in row or request.y_field not in row:
                return CompositionResult(
                    status="missing",
                    input_source_ref=request.source_ref,
                    message="chart row is missing the configured x/y field",
                )
            value = row[request.y_field]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return CompositionResult(
                    status="failed",
                    input_source_ref=request.source_ref,
                    message=f"chart y value is not numeric: {value!r}",
                )
            values.append((row[request.x_field], float(value)))
        try:
            content = self._render(request, values)
            stored = self.artifact_store.put_bytes(
                content,
                project_id=request.project_id,
                workflow_run_id=f"report_{request.report_run_id}",
                node_run_id=request.chart_key,
                artifact_type="chart",
                file_format="png",
                temporary=False,
                metadata={
                    "chart_key": request.chart_key,
                    "chart_type": request.chart_type,
                    "input_source_ref": request.source_ref.model_dump(mode="json"),
                },
                provenance={
                    "composer": "ChartComposer",
                    "report_run_id": request.report_run_id,
                    "input_source_ref": request.source_ref.model_dump(mode="json"),
                },
            )
        except (OSError, ValueError, RuntimeError) as exc:
            return CompositionResult(
                status="failed",
                input_source_ref=request.source_ref,
                message=f"chart composition failed: {exc}",
            )
        return CompositionResult(
            status="resolved",
            artifact=self._registered_artifact(stored, request),
            input_source_ref=request.source_ref,
        )

    @staticmethod
    def _render(request: ChartRequest, values: list[tuple[Any, float]]) -> bytes:
        import matplotlib
        from matplotlib import font_manager

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        labels = [str(item[0]) for item in values]
        numbers = [item[1] for item in values]
        system_fonts = font_manager.findSystemFonts()
        font_path = next(
            (
                path
                for name in ("notosanssc", "msyh", "simhei", "simsun")
                for path in system_fonts
                if name in Path(path).name.lower()
            ),
            None,
        )
        font = font_manager.FontProperties(fname=font_path) if font_path else None
        figure, axis = plt.subplots(figsize=(request.width, request.height), dpi=request.dpi)
        try:
            if request.chart_type == "line":
                axis.plot(labels, numbers, marker="o")
            elif request.chart_type == "pie":
                axis.pie(numbers, labels=labels, autopct="%1.1f%%")
            else:
                axis.bar(labels, numbers)
            axis.set_title(request.title, fontproperties=font)
            if request.chart_type != "pie":
                axis.set_xlabel(request.x_field, fontproperties=font)
                axis.set_ylabel(request.y_field, fontproperties=font)
                for label in [*axis.get_xticklabels(), *axis.get_yticklabels()]:
                    if font is not None:
                        label.set_fontproperties(font)
                figure.autofmt_xdate()
            output = io.BytesIO()
            figure.tight_layout()
            figure.savefig(output, format="png", dpi=request.dpi)
            return output.getvalue()
        finally:
            plt.close(figure)

    def _registered_artifact(self, stored: Any, request: ChartRequest) -> RegisteredArtifact:
        return RegisteredArtifact(
            artifact_id=stored.ref.id,
            artifact_type="chart",
            format=stored.ref.format,
            storage_uri=stored.ref.storage_uri,
            managed_path=str(
                self.artifact_store.path_for(stored.ref.id, project_id=request.project_id)
            ),
            workflow_run_id=stored.workflow_run_id,
            node_run_id=stored.node_run_id,
            metadata=stored.ref.metadata,
            provenance=stored.provenance,
            source_ref=SourceRef(
                source_type="generated_chart",
                source_id=stored.ref.id,
                permission_context=f"project:{request.project_id}",
                metadata={"input_source_ref": request.source_ref.model_dump(mode="json")},
            ),
        )


class MapFigureComposer:
    """Annotate an existing GIS image; it never executes a GIS operation."""

    def __init__(self, artifact_store: ArtifactStore) -> None:
        self.artifact_store = artifact_store

    def compose(self, request: MapFigureRequest) -> CompositionResult:
        source = request.source_artifact
        if source.source_ref.source_type != "workflow_artifact":
            return CompositionResult(
                status="failed",
                input_source_ref=source.source_ref,
                message="map figure input must be a Workflow Artifact",
            )
        if source.source_ref.permission_context != f"project:{request.project_id}":
            return CompositionResult(
                status="failed",
                input_source_ref=source.source_ref,
                message="map artifact is not authorized for this project",
            )
        for overlay in request.overlay_artifacts:
            if overlay.source_ref.source_type != "workflow_artifact":
                return CompositionResult(
                    status="failed",
                    input_source_ref=source.source_ref,
                    message="map overlay input must be a Workflow Artifact",
                )
            if overlay.source_ref.permission_context != f"project:{request.project_id}":
                return CompositionResult(
                    status="failed",
                    input_source_ref=source.source_ref,
                    message="map overlay is not authorized for this project",
                )
            if not overlay.managed_path or not Path(overlay.managed_path).is_file():
                return CompositionResult(
                    status="missing",
                    input_source_ref=source.source_ref,
                    message=f"map overlay file is missing: {overlay.artifact_id}",
                )
        if not source.managed_path:
            return CompositionResult(
                status="missing",
                input_source_ref=source.source_ref,
                message="map artifact has no managed path",
            )
        try:
            content = self._render(source.managed_path, request)
            stored = self.artifact_store.put_bytes(
                content,
                project_id=request.project_id,
                workflow_run_id=f"report_{request.report_run_id}",
                node_run_id=request.figure_key,
                artifact_type="map_export",
                file_format="png",
                temporary=False,
                metadata={
                    "figure_key": request.figure_key,
                    "source_artifact_id": source.artifact_id,
                },
                provenance={
                    "composer": "MapFigureComposer",
                    "source_artifact_id": source.artifact_id,
                    "source_workflow_run_id": source.workflow_run_id,
                    "source_node_run_id": source.node_run_id,
                    "overlay_artifact_ids": [
                        overlay.artifact_id for overlay in request.overlay_artifacts
                    ],
                },
            )
        except (OSError, ValueError, RuntimeError) as exc:
            return CompositionResult(
                status="failed",
                input_source_ref=source.source_ref,
                message=f"map composition failed: {exc}",
            )
        return CompositionResult(
            status="resolved",
            artifact=RegisteredArtifact(
                artifact_id=stored.ref.id,
                artifact_type="map_export",
                format=stored.ref.format,
                storage_uri=stored.ref.storage_uri,
                managed_path=str(
                    self.artifact_store.path_for(stored.ref.id, project_id=request.project_id)
                ),
                workflow_run_id=stored.workflow_run_id,
                node_run_id=stored.node_run_id,
                metadata=stored.ref.metadata,
                provenance=stored.provenance,
                source_ref=SourceRef(
                    source_type="map_export",
                    source_id=stored.ref.id,
                    permission_context=f"project:{request.project_id}",
                    metadata={"source_artifact_id": source.artifact_id},
                ),
            ),
            input_source_ref=source.source_ref,
        )

    @staticmethod
    def _render(path: str, request: MapFigureRequest) -> bytes:
        if Path(path).suffix.lower() in {".tif", ".tiff", ".img", ".vrt"}:
            return MapFigureComposer._render_raster(path, request)
        if Path(path).suffix.lower() in {".geojson", ".json", ".gpkg", ".shp"}:
            return MapFigureComposer._render_vector(path, request)
        return MapFigureComposer._render_image(path, request)

    @staticmethod
    def _render_vector(path: str, request: MapFigureRequest) -> bytes:
        """Render an existing vector Workflow Artifact without running GIS."""

        import geopandas as gpd
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib import font_manager

        frame = gpd.read_file(path)
        if frame.empty:
            raise ValueError("vector Workflow Artifact contains no features")
        font_path = next(
            (
                candidate
                for name in ("notosanssc", "msyh", "simhei", "simsun")
                for candidate in font_manager.findSystemFonts()
                if name in Path(candidate).name.lower()
            ),
            None,
        )
        font = font_manager.FontProperties(fname=font_path) if font_path else None
        figure, axis = plt.subplots(figsize=(10, 7), dpi=160)
        try:
            frame.plot(
                ax=axis,
                facecolor="#60a5fa",
                edgecolor="#0f3d63",
                linewidth=0.8,
                alpha=0.55,
            )
            axis.set_aspect("equal")
            axis.set_axis_off()
            if request.title:
                axis.set_title(
                    request.title,
                    loc="left",
                    fontsize=13,
                    pad=12,
                    fontproperties=font,
                )
            if request.show_north_arrow:
                axis.annotate(
                    "N",
                    xy=(0.94, 0.88),
                    xytext=(0.94, 0.72),
                    xycoords="axes fraction",
                    textcoords="axes fraction",
                    ha="center",
                    va="center",
                    fontsize=12,
                    arrowprops={"arrowstyle": "-|>", "lw": 1.5, "color": "black"},
                )
            output = io.BytesIO()
            figure.savefig(output, format="PNG", bbox_inches="tight", facecolor="white")
            return output.getvalue()
        finally:
            plt.close(figure)

    @staticmethod
    def _render_image(path: str, request: MapFigureRequest) -> bytes:
        from PIL import Image, ImageDraw, ImageFont

        source_path = Path(path)
        if not source_path.is_file():
            raise FileNotFoundError(source_path)
        with Image.open(source_path) as original:
            image = original.convert("RGB")
        if request.header_height:
            canvas = Image.new("RGB", (image.width, image.height + request.header_height), "white")
            canvas.paste(image, (0, request.header_height))
        else:
            canvas = image
        draw = ImageDraw.Draw(canvas)
        font = ImageFont.load_default()
        if request.title:
            draw.text((12, 12), request.title, fill="black", font=font)
        if request.show_north_arrow:
            x = canvas.width - 28
            y = 16
            draw.line((x, y + 26, x, y), fill="black", width=2)
            draw.polygon([(x, y), (x - 5, y + 9), (x + 5, y + 9)], fill="black")
            draw.text((x - 4, y + 30), "N", fill="black", font=font)
        output = io.BytesIO()
        canvas.save(output, format="PNG")
        return output.getvalue()

    @staticmethod
    def _render_raster(path: str, request: MapFigureRequest) -> bytes:
        """Render real raster values and approved vector overlays.

        This is a presentation step only: it reads the existing Workflow
        artifacts, normalizes display contrast, and draws their coordinates.
        It does not execute a GIS operation or create a derived layer.
        """

        import matplotlib
        import numpy as np
        import rasterio

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib import font_manager

        def _font():
            system_fonts = font_manager.findSystemFonts()
            font_path = next(
                (
                    candidate
                    for name in ("notosanssc", "msyh", "simhei", "simsun")
                    for candidate in system_fonts
                    if name in Path(candidate).name.lower()
                ),
                None,
            )
            return font_manager.FontProperties(fname=font_path) if font_path else None

        def _plot_geometry(axis: Any, geometry: dict[str, Any]) -> None:
            geometry_type = str(geometry.get("type") or "")
            coordinates = geometry.get("coordinates")
            if geometry_type in {"Polygon", "MultiLineString", "MultiPolygon"}:
                groups = coordinates or []
                if geometry_type == "MultiPolygon":
                    groups = [ring for polygon in groups for ring in polygon]
                for ring in groups:
                    if ring and isinstance(ring[0], (list, tuple)):
                        xs, ys = zip(*ring, strict=True)
                        axis.plot(xs, ys, color="#C0392B", linewidth=1.5)
            elif geometry_type == "LineString":
                if coordinates:
                    xs, ys = zip(*coordinates, strict=True)
                    axis.plot(xs, ys, color="#C0392B", linewidth=1.5)
            elif geometry_type == "MultiPoint":
                if coordinates:
                    xs, ys = zip(*coordinates, strict=True)
                    axis.scatter(xs, ys, color="#C0392B", s=12)
            elif geometry_type == "Point" and coordinates:
                axis.scatter([coordinates[0]], [coordinates[1]], color="#C0392B", s=18)

        source_path = Path(path)
        if not source_path.is_file():
            raise FileNotFoundError(source_path)
        with rasterio.open(source_path) as dataset:
            band = dataset.read(1, masked=True).astype("float64")
            valid = np.asarray(band.compressed(), dtype="float64")
            valid = valid[np.isfinite(valid)]
            if valid.size == 0:
                raise ValueError("raster contains no finite display values")
            low, high = np.percentile(valid, [2, 98])
            if not np.isfinite(low) or not np.isfinite(high):
                raise ValueError("raster display range is not finite")
            if high <= low:
                low = float(valid.min())
                high = float(valid.max())
            if high <= low:
                low -= 1.0
                high += 1.0
            bounds = dataset.bounds
            extent = (bounds.left, bounds.right, bounds.bottom, bounds.top)
            crs_label = dataset.crs.to_string() if dataset.crs else "CRS 未记录"
            raster_width = dataset.width
            raster_height = dataset.height

        figure, axis = plt.subplots(figsize=(8.4, 5.6), dpi=150)
        font = _font()
        try:
            image = axis.imshow(
                band,
                cmap="terrain",
                vmin=low,
                vmax=high,
                extent=extent,
                origin="upper",
                interpolation="nearest",
            )
            colorbar = figure.colorbar(
                image,
                ax=axis,
                fraction=0.046,
                pad=0.04,
                format="%.8f",
            )
            colorbar.set_label("栅格值（Workflow Artifact）", fontproperties=font)
            overlay_count = 0
            for overlay in request.overlay_artifacts:
                overlay_data = json.loads(Path(overlay.managed_path).read_text(encoding="utf-8"))
                features = overlay_data.get("features", [])
                for feature in features:
                    geometry = feature.get("geometry") or {}
                    _plot_geometry(axis, geometry)
                    overlay_count += 1
            axis.set_title(request.title, fontproperties=font)
            axis.set_xlabel("X（米）", fontproperties=font)
            axis.set_ylabel("Y（米）", fontproperties=font)
            axis.text(
                0.01,
                0.01,
                (
                    f"CRS: {crs_label} | 栅格范围：{raster_width}×{raster_height}像元 "
                    f"| 边界要素：{overlay_count}"
                ),
                transform=axis.transAxes,
                fontsize=7,
                color="#34495E",
                fontproperties=font,
            )
            axis.grid(color="white", alpha=0.35, linewidth=0.5)
            if request.show_north_arrow:
                axis.annotate(
                    "N",
                    xy=(0.94, 0.90),
                    xytext=(0.94, 0.72),
                    xycoords="axes fraction",
                    ha="center",
                    va="center",
                    fontproperties=font,
                    arrowprops={"arrowstyle": "-|>", "color": "#1F2937", "lw": 1.5},
                )
            output = io.BytesIO()
            figure.tight_layout()
            figure.savefig(output, format="png", dpi=150)
            return output.getvalue()
        finally:
            plt.close(figure)
