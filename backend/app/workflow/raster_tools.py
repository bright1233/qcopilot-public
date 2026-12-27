from __future__ import annotations

import ast
import heapq
import json
import operator
from dataclasses import dataclass
from typing import Any

import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.enums import Resampling
from rasterio.features import rasterize, shapes
from rasterio.fill import fillnodata
from rasterio.io import MemoryFile
from rasterio.mask import mask as raster_mask
from rasterio.transform import Affine
from rasterio.warp import calculate_default_transform, reproject

from app.workflow.artifacts import ArtifactStore
from app.workflow.compiler import ExecutableNode
from app.workflow.runtime import ExecutionContext
from app.workflow.schemas import ArtifactRef, RasterMetadata, ToolExecutionResult
from app.workflow.vector_tools import GISExecutionError


@dataclass
class RasterData:
    array: np.ndarray
    profile: dict[str, Any]

    @property
    def metadata(self) -> RasterMetadata:
        transform: Affine = self.profile["transform"]
        bounds = rasterio.transform.array_bounds(
            self.profile["height"], self.profile["width"], transform
        )
        return RasterMetadata(
            width=self.profile["width"],
            height=self.profile["height"],
            band_count=self.profile["count"],
            dtype=str(self.profile["dtype"]),
            nodata=self.profile.get("nodata"),
            resolution_x=abs(transform.a),
            resolution_y=abs(transform.e),
            crs=str(self.profile["crs"]) if self.profile.get("crs") else None,
            transform=list(transform),
            bbox=[bounds[0], bounds[1], bounds[2], bounds[3]],
        )


class RasterCatalog:
    def __init__(self, rasters: dict[str, RasterData] | None = None) -> None:
        self.rasters = dict(rasters or {})

    def get(self, key: str) -> RasterData:
        try:
            return self.rasters[key]
        except KeyError as exc:
            raise GISExecutionError(f"raster input is not available: {key}") from exc

    def put(self, key: str, raster: RasterData) -> None:
        self.rasters[key] = raster


class RasterioToolAdapter:
    RESAMPLING = {
        "nearest": Resampling.nearest,
        "bilinear": Resampling.bilinear,
        "cubic": Resampling.cubic,
        "average": Resampling.average,
    }

    def __init__(self, artifact_store: ArtifactStore | None = None) -> None:
        self.artifact_store = artifact_store or ArtifactStore()

    def run(
        self,
        node: ExecutableNode,
        inputs: dict[str, Any],
        params: dict[str, Any],
        context: ExecutionContext,
    ) -> ToolExecutionResult:
        method = getattr(self, node.node.tool_name.split(".", 1)[1])
        value = method(inputs, params, context)
        if isinstance(value, ToolExecutionResult):
            return value
        return self._store(value, node, context)

    def clip(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        raster = _raster(inputs, "input", context)
        mask = inputs.get("mask")
        # Layer bindings are resolved to catalog keys by the shared workflow
        # runtime.  Resolve a vector mask through the same catalog contract as
        # raster inputs before passing its geometries to rasterio.mask.
        if isinstance(mask, ArtifactRef) and context.data_catalog is not None:
            mask = context.data_catalog.get(mask.id)
        elif isinstance(mask, str) and context.data_catalog is not None:
            mask = context.data_catalog.get(mask)
        if mask is None or not hasattr(mask, "geometry"):
            raise GISExecutionError("raster.clip needs a polygon mask")
        shapes = [item.__geo_interface__ for item in mask.geometry]
        with MemoryFile() as memory:
            with memory.open(**raster.profile) as dataset:
                dataset.write(raster.array)
                array, transform = raster_mask(
                    dataset,
                    shapes,
                    crop=bool(params.get("crop", True)),
                    all_touched=bool(params.get("all_touched", False)),
                    nodata=params.get("nodata", raster.profile.get("nodata")),
                )
        profile = {
            **raster.profile,
            "height": array.shape[1],
            "width": array.shape[2],
            "transform": transform,
        }
        return RasterData(array, profile)

    def reproject(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        source = _raster(inputs, "input", context)
        target_crs = params.get("target_crs")
        if not target_crs:
            raise GISExecutionError("target_crs is required")
        transform, width, height = calculate_default_transform(
            source.profile["crs"],
            target_crs,
            source.profile["width"],
            source.profile["height"],
            *rasterio.transform.array_bounds(
                source.profile["height"], source.profile["width"], source.profile["transform"]
            ),
        )
        if params.get("resolution"):
            resolution = float(params["resolution"])
            width = max(1, int(abs((transform.c + transform.a * width) - transform.c) / resolution))
            height = max(
                1, int(abs((transform.f + transform.e * height) - transform.f) / resolution)
            )
        destination = np.full(
            (source.profile["count"], height, width),
            source.profile.get("nodata", 0),
            dtype=source.array.dtype,
        )
        resampling = self._resampling(params.get("resampling", "nearest"))
        for index in range(source.profile["count"]):
            reproject(
                source=source.array[index],
                destination=destination[index],
                src_transform=source.profile["transform"],
                src_crs=source.profile["crs"],
                dst_transform=transform,
                dst_crs=target_crs,
                src_nodata=source.profile.get("nodata"),
                dst_nodata=source.profile.get("nodata"),
                resampling=resampling,
            )
        profile = {
            **source.profile,
            "crs": target_crs,
            "transform": transform,
            "width": width,
            "height": height,
        }
        return RasterData(destination, profile)

    def resample(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        source = _raster(inputs, "input", context)
        resolution = float(params.get("resolution", abs(source.profile["transform"].a)))
        scale = abs(source.profile["transform"].a) / resolution
        height = max(1, int(round(source.profile["height"] * scale)))
        width = max(1, int(round(source.profile["width"] * scale)))
        destination = np.empty((source.profile["count"], height, width), dtype=source.array.dtype)
        transform = source.profile["transform"] * source.profile["transform"].scale(
            1 / scale, 1 / scale
        )
        for index in range(source.profile["count"]):
            reproject(
                source=source.array[index],
                destination=destination[index],
                src_transform=source.profile["transform"],
                src_crs=source.profile["crs"],
                dst_transform=transform,
                dst_crs=source.profile["crs"],
                resampling=self._resampling(params.get("resampling", "nearest")),
            )
        return RasterData(
            destination,
            {**source.profile, "width": width, "height": height, "transform": transform},
        )

    def calculate(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        source = _raster(inputs, "input", context)
        result = _safe_raster_expression(str(params.get("expression", "")), source.array)
        array = np.asarray(result, dtype=np.float32)
        if array.ndim == 2:
            array = array[np.newaxis, ...]
        return RasterData(array, {**source.profile, "count": 1, "dtype": "float32"})

    def slope(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        source = _raster(inputs, "dem", context)
        data = source.array[0].astype(np.float32)
        dx = float(abs(source.profile["transform"].a))
        dy = float(abs(source.profile["transform"].e))
        gradient_y, gradient_x = np.gradient(data, dy, dx)
        slope = np.degrees(np.arctan(np.sqrt(gradient_x**2 + gradient_y**2)))
        if params.get("unit") == "percent":
            slope = np.tan(np.radians(slope)) * 100
        return RasterData(
            slope[np.newaxis, ...].astype(np.float32),
            {**source.profile, "count": 1, "dtype": "float32"},
        )

    def aspect(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        source = _raster(inputs, "dem", context)
        data = source.array[0].astype(np.float32)
        dy, dx = np.gradient(
            data, abs(source.profile["transform"].e), abs(source.profile["transform"].a)
        )
        aspect = (np.degrees(np.arctan2(-dx, dy)) + 360) % 360
        return RasterData(
            aspect[np.newaxis, ...].astype(np.float32),
            {**source.profile, "count": 1, "dtype": "float32"},
        )

    def hillshade(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        """Create a deterministic hillshade from a single-band DEM."""
        source = _raster(inputs, "dem", context)
        _require_single_band(source, "hillshade DEM")
        _require_projected(source, "hillshade DEM")
        azimuth = float(params.get("azimuth", 315))
        altitude = float(params.get("altitude", 45))
        z_factor = float(params.get("z_factor", 1))
        if not 0 <= azimuth <= 360:
            raise GISExecutionError("hillshade azimuth must be between 0 and 360 degrees")
        if not 0 < altitude <= 90:
            raise GISExecutionError("hillshade altitude must be greater than 0 and at most 90")
        if z_factor <= 0:
            raise GISExecutionError("hillshade z_factor must be greater than 0")
        data = source.array[0].astype(np.float32)
        nodata = source.profile.get("nodata")
        valid = np.isfinite(data)
        if nodata is not None:
            valid &= data != float(nodata)
        if not np.any(valid):
            raise GISExecutionError("hillshade DEM contains no valid pixels")
        # Fill only invalid cells for the gradient calculation, then restore
        # the mask. This keeps NoData from leaking into the result perimeter.
        fill_value = float(np.nanmean(data[valid]))
        work = np.where(valid, data, fill_value) * z_factor
        dx = float(abs(source.profile["transform"].a))
        dy = float(abs(source.profile["transform"].e))
        gradient_y, gradient_x = np.gradient(work, dy, dx)
        slope = np.arctan(np.sqrt(gradient_x**2 + gradient_y**2))
        aspect = np.arctan2(-gradient_x, gradient_y)
        zenith = np.radians(90 - altitude)
        azimuth_rad = np.radians(360 - azimuth + 90)
        shade = (
            np.cos(zenith) * np.cos(slope)
            + np.sin(zenith) * np.sin(slope) * np.cos(azimuth_rad - aspect)
        ) * 255
        output_nodata = float(nodata) if nodata is not None else -9999.0
        result = np.where(valid, np.clip(shade, 0, 255), output_nodata).astype(np.float32)
        return RasterData(
            result[np.newaxis, ...],
            {
                **source.profile,
                "count": 1,
                "dtype": "float32",
                "nodata": output_nodata,
            },
        )

    def normalize(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        """Normalize a single-band raster to a bounded numeric range."""
        source = _raster(inputs, "input", context)
        _require_single_band(source, "normalize input")
        data = source.array[0].astype(np.float32)
        valid = np.isfinite(data)
        nodata = source.profile.get("nodata")
        if nodata is not None:
            valid &= data != float(nodata)
        if not np.any(valid):
            raise GISExecutionError("normalize input contains no valid cells")
        source_min = params.get("min")
        source_max = params.get("max")
        low = float(np.min(data[valid]) if source_min is None else source_min)
        high = float(np.max(data[valid]) if source_max is None else source_max)
        if high <= low:
            raise GISExecutionError("normalize requires max greater than min")
        target_min = float(params.get("target_min", 0))
        target_max = float(params.get("target_max", 1))
        if target_max <= target_min:
            raise GISExecutionError("normalize target_max must be greater than target_min")
        scaled = (data - low) / (high - low)
        scaled = np.clip(scaled, 0, 1) * (target_max - target_min) + target_min
        output_nodata = float(params.get("nodata", -9999.0))
        result = np.where(valid, scaled, output_nodata).astype(np.float32)
        return RasterData(
            result[np.newaxis, ...],
            {**source.profile, "count": 1, "dtype": "float32", "nodata": output_nodata},
        )

    def focal_statistics(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        """Calculate a bounded moving-window statistic without external plugins."""
        source = _raster(inputs, "input", context)
        _require_single_band(source, "focal_statistics input")
        data = source.array[0].astype(np.float32)
        size = int(params.get("size", 3))
        if size < 3 or size > 31 or size % 2 == 0:
            raise GISExecutionError("focal_statistics size must be an odd number between 3 and 31")
        if data.size > 2_000_000:
            raise GISExecutionError("focal_statistics input is too large for the local executor")
        nodata = source.profile.get("nodata")
        valid = np.isfinite(data)
        if nodata is not None:
            valid &= data != float(nodata)
        work = np.where(valid, data, np.nan)
        radius = size // 2
        padded = np.pad(work, radius, mode="constant", constant_values=np.nan)
        windows = np.lib.stride_tricks.sliding_window_view(padded, (size, size))
        statistic = str(params.get("statistic", "mean"))
        operations = {
            "mean": np.nanmean,
            "median": np.nanmedian,
            "min": np.nanmin,
            "max": np.nanmax,
            "sum": np.nansum,
        }
        if statistic not in operations:
            raise GISExecutionError("unsupported focal statistic")
        with np.errstate(all="ignore"):
            result = operations[statistic](windows, axis=(-2, -1))
        output_nodata = float(params.get("nodata", nodata if nodata is not None else -9999.0))
        result = np.where(np.isfinite(result), result, output_nodata).astype(np.float32)
        return RasterData(
            result[np.newaxis, ...],
            {**source.profile, "count": 1, "dtype": "float32", "nodata": output_nodata},
        )

    def fill_nodata(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        source = _raster(inputs, "input", context)
        nodata = source.profile.get("nodata")
        if nodata is None:
            raise GISExecutionError("fill_nodata requires an input nodata value")
        array = source.array.astype(np.float32).copy()
        valid_mask = np.isfinite(array) & (array != float(nodata))
        if not np.any(valid_mask):
            raise GISExecutionError("fill_nodata input contains no valid cells")
        distance = float(params.get("max_distance", 100))
        if distance <= 0:
            raise GISExecutionError("fill_nodata max_distance must be positive")
        for index in range(array.shape[0]):
            array[index] = fillnodata(
                array[index], mask=valid_mask[index].astype("uint8"),
                max_search_distance=distance, smoothing_iterations=int(params.get("smoothing", 0)),
            )
        return RasterData(array, {**source.profile, "dtype": "float32"})

    def mosaic(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        sources = [_raster(inputs, key, context) for key in ("raster_1", "raster_2")]
        first = sources[0]
        for index, source in enumerate(sources[1:], start=2):
            if (
                source.profile["width"] != first.profile["width"]
                or source.profile["height"] != first.profile["height"]
                or source.profile["transform"] != first.profile["transform"]
                or not _crs_equal(source.profile.get("crs"), first.profile.get("crs"))
                or source.profile.get("count") != first.profile.get("count")
            ):
                raise GISExecutionError(f"raster_{index} is not aligned with raster_1")
        nodata = first.profile.get("nodata")
        result = first.array.astype(np.float32).copy()
        for source in sources[1:]:
            valid = np.isfinite(source.array)
            if nodata is not None:
                valid &= source.array != float(nodata)
            result = np.where(valid, source.array, result)
        return RasterData(result, {**first.profile, "dtype": "float32"})

    def stack_bands(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        sources = [
            _raster(inputs, key, context)
            for key in ("raster_1", "raster_2", "raster_3", "raster_4")
            if inputs.get(key) is not None
        ]
        if len(sources) < 2:
            raise GISExecutionError("stack_bands requires at least two rasters")
        first = sources[0]
        for index, source in enumerate(sources[1:], start=2):
            if (
                source.profile["width"] != first.profile["width"]
                or source.profile["height"] != first.profile["height"]
                or source.profile["transform"] != first.profile["transform"]
                or not _crs_equal(source.profile.get("crs"), first.profile.get("crs"))
            ):
                raise GISExecutionError(f"raster_{index} is not aligned with raster_1")
        array = np.concatenate([source.array for source in sources], axis=0).astype(np.float32)
        return RasterData(array, {**first.profile, "count": array.shape[0], "dtype": "float32"})

    def curvature(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        source = _raster(inputs, "dem", context)
        _require_single_band(source, "curvature DEM")
        data = source.array[0].astype(np.float32)
        dy = abs(float(source.profile["transform"].e))
        dx = abs(float(source.profile["transform"].a))
        first_y, first_x = np.gradient(data, dy, dx)
        second_x = np.gradient(first_x, dx, axis=1)
        second_y = np.gradient(first_y, dy, axis=0)
        result = (second_x + second_y).astype(np.float32)
        return RasterData(
            result[np.newaxis, ...], {**source.profile, "count": 1, "dtype": "float32"}
        )

    def tpi(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        source = _raster(inputs, "dem", context)
        _require_single_band(source, "tpi DEM")
        focal = self.focal_statistics(
            {"input": source}, {"size": params.get("size", 3), "statistic": "mean"}, context
        )
        result = source.array[0].astype(np.float32) - focal.array[0]
        return RasterData(
            result[np.newaxis, ...], {**source.profile, "count": 1, "dtype": "float32"}
        )

    def tri(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        source = _raster(inputs, "dem", context)
        _require_single_band(source, "tri DEM")
        data = source.array[0].astype(np.float32)
        size = int(params.get("size", 3))
        if size < 3 or size > 31 or size % 2 == 0:
            raise GISExecutionError("tri size must be an odd number between 3 and 31")
        radius = size // 2
        padded = np.pad(data, radius, mode="edge")
        windows = np.lib.stride_tricks.sliding_window_view(padded, (size, size))
        center = data[..., None, None]
        result = np.sqrt(np.mean((windows - center) ** 2, axis=(-2, -1))).astype(np.float32)
        return RasterData(
            result[np.newaxis, ...], {**source.profile, "count": 1, "dtype": "float32"}
        )

    def roughness(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        source = _raster(inputs, "dem", context)
        _require_single_band(source, "roughness DEM")
        data = source.array[0].astype(np.float32)
        size = int(params.get("size", 3))
        if size < 3 or size > 31 or size % 2 == 0:
            raise GISExecutionError("roughness size must be an odd number between 3 and 31")
        radius = size // 2
        padded = np.pad(data, radius, mode="edge")
        windows = np.lib.stride_tricks.sliding_window_view(padded, (size, size))
        result = (np.max(windows, axis=(-2, -1)) - np.min(windows, axis=(-2, -1))).astype(
            np.float32
        )
        return RasterData(
            result[np.newaxis, ...], {**source.profile, "count": 1, "dtype": "float32"}
        )

    def zonal_statistics(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> ToolExecutionResult:
        """Append per-zone raster statistics to a polygon layer."""
        raster = _raster(inputs, "raster", context)
        zones = _vector(inputs, "zones", context)
        if zones.empty:
            raise GISExecutionError("zonal_statistics requires at least one polygon zone")
        _require_single_band(raster, "zonal_statistics raster")
        if zones.crs and raster.profile.get("crs") and not _crs_equal(
            zones.crs, raster.profile["crs"]
        ):
            raise GISExecutionError("zonal_statistics requires matching raster and zone CRS")
        if zones.crs is None or raster.profile.get("crs") is None:
            raise GISExecutionError("zonal_statistics requires CRS on both inputs")
        requested = params.get("statistics", ["count", "min", "max", "mean", "sum"])
        if not isinstance(requested, list) or not requested:
            raise GISExecutionError("statistics must be a non-empty list")
        allowed = {"count", "min", "max", "mean", "sum"}
        if any(item not in allowed for item in requested):
            raise GISExecutionError("statistics contains an unsupported metric")
        prefix = str(params.get("field_prefix", "r_"))
        if len(prefix) > 20:
            raise GISExecutionError("field_prefix is too long")
        data = raster.array[0].astype(np.float64)
        valid_data = np.isfinite(data)
        nodata = raster.profile.get("nodata")
        if nodata is not None:
            valid_data &= data != float(nodata)
        transform = raster.profile["transform"]
        height, width = raster.profile["height"], raster.profile["width"]
        result = zones.copy()
        for metric in requested:
            result[f"{prefix}{metric}"] = None
        for row_index, geometry in enumerate(zones.geometry):
            if geometry is None or geometry.is_empty:
                values = np.asarray([], dtype=np.float64)
            else:
                zone_mask = rasterize(
                    [(geometry, 1)],
                    out_shape=(height, width),
                    transform=transform,
                    fill=0,
                    all_touched=bool(params.get("all_touched", False)),
                    dtype="uint8",
                ).astype(bool)
                values = data[zone_mask & valid_data]
            for metric in requested:
                field = f"{prefix}{metric}"
                if metric == "count":
                    value: float | int | None = int(values.size)
                elif values.size == 0:
                    value = None
                elif metric == "min":
                    value = float(np.min(values))
                elif metric == "max":
                    value = float(np.max(values))
                elif metric == "mean":
                    value = float(np.mean(values))
                else:
                    value = float(np.sum(values))
                result.iat[row_index, result.columns.get_loc(field)] = value
        return self._store_vector(result, node=getattr(context, "node", None), context=context)

    def weighted_overlay(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        """Weighted sum of two to four already-aligned single-band rasters."""
        sources = [
            _raster(inputs, key, context)
            for key in ("raster_1", "raster_2", "raster_3", "raster_4")
            if inputs.get(key) is not None
        ]
        if len(sources) < 2:
            raise GISExecutionError("weighted_overlay requires at least two rasters")
        for index, source in enumerate(sources, start=1):
            _require_single_band(source, f"weighted_overlay raster_{index}")
        weights = params.get("weights")
        if not isinstance(weights, list) or len(weights) != len(sources):
            raise GISExecutionError("weights count must match the connected raster count")
        try:
            weights = [float(item) for item in weights]
        except (TypeError, ValueError) as exc:
            raise GISExecutionError("weights must be numeric") from exc
        if any(item < 0 or item > 1 for item in weights) or not np.isclose(sum(weights), 1.0):
            raise GISExecutionError("weights must be between 0 and 1 and sum to 1")
        first = sources[0]
        for index, current in enumerate(sources[1:], start=2):
            if (
                current.profile["width"] != first.profile["width"]
                or current.profile["height"] != first.profile["height"]
                or not _crs_equal(current.profile.get("crs"), first.profile.get("crs"))
                or current.profile["transform"] != first.profile["transform"]
            ):
                raise GISExecutionError(f"raster_{index} is not aligned with raster_1")
            if current.profile["count"] < 1:
                raise GISExecutionError(f"raster_{index} has no bands")
        arrays = [item.array[0].astype(np.float32) for item in sources]
        valid = np.ones_like(arrays[0], dtype=bool)
        for source, array in zip(sources, arrays, strict=True):
            valid &= np.isfinite(array)
            if source.profile.get("nodata") is not None:
                valid &= array != float(source.profile["nodata"])
        if bool(params.get("require_normalized", False)):
            for index, (array, source) in enumerate(zip(arrays, sources, strict=True), start=1):
                source_valid = np.isfinite(array)
                if source.profile.get("nodata") is not None:
                    source_valid &= array != float(source.profile["nodata"])
                if np.any(source_valid & ((array < 0) | (array > 1))):
                    raise GISExecutionError(
                        f"weighted_overlay raster_{index} must be normalized to the 0-1 range"
                    )
        combined = sum(array * weight for array, weight in zip(arrays, weights, strict=True))
        output_nodata = params.get("nodata")
        if output_nodata is None:
            output_nodata = first.profile.get("nodata", -9999.0)
        result = np.where(valid, combined, float(output_nodata)).astype(np.float32)
        return RasterData(
            result[np.newaxis, ...],
            {
                **first.profile,
                "count": 1,
                "dtype": "float32",
                "nodata": float(output_nodata),
            },
        )

    def rasterize_vector(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        """Burn a vector layer onto the grid of a template raster."""
        template = _raster(inputs, "template", context)
        vector = _vector(inputs, "vector", context)
        _require_projected(template, "rasterize template raster")
        if vector.empty:
            raise GISExecutionError("rasterize_vector requires at least one feature")
        if vector.crs is None or template.profile.get("crs") is None:
            raise GISExecutionError("rasterize_vector requires CRS on both inputs")
        if not _crs_equal(vector.crs, template.profile["crs"]):
            raise GISExecutionError("rasterize_vector requires matching vector and template CRS")
        field = params.get("value_field")
        if field is not None and field not in vector.columns:
            raise GISExecutionError(f"rasterize_vector field does not exist: {field}")
        default_value = params.get("default_value", 1)
        shapes_to_burn = []
        for _, row in vector.iterrows():
            geometry = row.geometry
            if geometry is None or geometry.is_empty:
                continue
            value = row[field] if field else default_value
            try:
                value = float(value)
            except (TypeError, ValueError) as exc:
                raise GISExecutionError("rasterize_vector burn values must be numeric") from exc
            shapes_to_burn.append((geometry, value))
        if not shapes_to_burn:
            raise GISExecutionError("rasterize_vector has no valid geometries")
        fill = float(params.get("fill", 0))
        array = rasterize(
            shapes_to_burn,
            out_shape=(template.profile["height"], template.profile["width"]),
            transform=template.profile["transform"],
            fill=fill,
            all_touched=bool(params.get("all_touched", False)),
            dtype="float32",
        )
        nodata = params.get("nodata", template.profile.get("nodata"))
        return RasterData(
            array[np.newaxis, ...],
            {**template.profile, "count": 1, "dtype": "float32", "nodata": nodata},
        )

    def proximity(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        """Calculate distance to selected cells in a categorical raster."""
        source = _raster(inputs, "input", context)
        _require_single_band(source, "proximity input")
        _require_projected(source, "proximity input")
        data = source.array[0].astype(np.float64)
        valid = np.isfinite(data)
        if source.profile.get("nodata") is not None:
            valid &= data != float(source.profile["nodata"])
        target_values = params.get("target_values", [1])
        if not isinstance(target_values, list) or not target_values:
            raise GISExecutionError("target_values must be a non-empty array")
        try:
            target = valid & np.isin(data, [float(value) for value in target_values])
        except (TypeError, ValueError) as exc:
            raise GISExecutionError("target_values must be numeric") from exc
        if not np.any(target):
            raise GISExecutionError("proximity input contains no target cells")
        height, width = data.shape
        if height * width > 2_000_000:
            raise GISExecutionError("proximity input is too large for the local exact executor")
        target_rows, target_cols = np.where(target)
        rows, cols = np.indices(data.shape)
        px = abs(float(source.profile["transform"].a))
        py = abs(float(source.profile["transform"].e))
        distances = np.full(data.shape, np.inf, dtype=np.float64)
        # Chunk targets to keep peak memory bounded while retaining exact Euclidean distance.
        for start in range(0, target_rows.size, 256):
            row_chunk = target_rows[start : start + 256]
            col_chunk = target_cols[start : start + 256]
            distances = np.minimum(
                distances,
                np.min(
                    ((rows[..., None] - row_chunk) * py) ** 2
                    + ((cols[..., None] - col_chunk) * px) ** 2,
                    axis=2,
                )
                ** 0.5,
            )
        nodata = params.get("nodata", source.profile.get("nodata", -9999.0))
        result = np.where(valid, distances, float(nodata)).astype(np.float32)
        return RasterData(
            result[np.newaxis, ...],
            {**source.profile, "count": 1, "dtype": "float32", "nodata": float(nodata)},
        )

    def idw_interpolation(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        """Interpolate point values to a template raster using inverse distance weighting."""
        template = _raster(inputs, "template", context)
        points = _vector(inputs, "points", context)
        _require_single_band(template, "idw template raster")
        _require_projected(template, "idw template raster")
        if points.empty:
            raise GISExecutionError("idw_interpolation requires at least one point")
        if points.crs is None or not _crs_equal(points.crs, template.profile.get("crs")):
            raise GISExecutionError("idw_interpolation requires matching projected CRS")
        if not all(
            geometry.geom_type == "Point" for geometry in points.geometry if geometry is not None
        ):
            raise GISExecutionError("idw_interpolation only accepts point geometries")
        field = str(params.get("value_field", ""))
        if not field or field not in points.columns:
            raise GISExecutionError("idw_interpolation requires an existing value_field")
        try:
            values = points[field].astype(float).to_numpy()
        except (TypeError, ValueError) as exc:
            raise GISExecutionError("idw value_field must be numeric") from exc
        valid_points = np.isfinite(values) & points.geometry.notna().to_numpy()
        if not np.any(valid_points):
            raise GISExecutionError("idw_interpolation has no valid point values")
        coords = np.array(
            [
                (geometry.x, geometry.y)
                for geometry, ok in zip(points.geometry, valid_points, strict=True)
                if ok
            ],
            dtype=np.float64,
        )
        values = values[valid_points]
        power = float(params.get("power", 2))
        radius = params.get("radius")
        radius = None if radius in (None, "") else float(radius)
        min_points = int(params.get("min_points", 1))
        if power <= 0 or (radius is not None and radius <= 0) or min_points < 1:
            raise GISExecutionError("idw power/radius/min_points parameters are invalid")
        height, width = template.profile["height"], template.profile["width"]
        if height * width > 2_000_000:
            raise GISExecutionError("idw template is too large for the local executor")
        transform = template.profile["transform"]
        rows, cols = np.indices((height, width))
        xs, ys = rasterio.transform.xy(transform, rows, cols, offset="center")
        grid = np.column_stack((np.asarray(xs).ravel(), np.asarray(ys).ravel()))
        output = np.full(grid.shape[0], float(params.get("nodata", -9999.0)), dtype=np.float64)
        for start in range(0, grid.shape[0], 4096):
            chunk = grid[start : start + 4096]
            distances = np.sqrt(((chunk[:, None, :] - coords[None, :, :]) ** 2).sum(axis=2))
            exact = distances == 0
            exact_rows = np.any(exact, axis=1)
            output[start : start + len(chunk)][exact_rows] = values[
                np.argmax(exact[exact_rows], axis=1)
            ]
            remaining = ~exact_rows
            if np.any(remaining):
                selected = distances[remaining]
                if radius is not None:
                    selected = np.where(selected <= radius, selected, np.inf)
                available = np.isfinite(selected).sum(axis=1)
                usable = available >= min_points
                if np.any(usable):
                    weights = np.where(
                        np.isfinite(selected[usable]), selected[usable] ** (-power), 0.0
                    )
                    output[start : start + len(chunk)][np.where(remaining)[0][usable]] = (
                        (weights * values[None, :]).sum(axis=1) / weights.sum(axis=1)
                    )
        array = output.reshape(height, width).astype(np.float32)
        return RasterData(
            array[np.newaxis, ...],
            {
                **template.profile,
                "count": 1,
                "dtype": "float32",
                "nodata": float(params.get("nodata", -9999.0)),
            },
        )

    def nearest_interpolation(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        """Interpolate point values with the nearest observed sample."""
        from scipy.interpolate import griddata

        template, coords, values, grid = _point_interpolation_grid(
            inputs, params, context, "nearest_interpolation"
        )
        output = griddata(coords, values, grid, method="nearest")
        return _interpolation_raster(template, output, params)

    def tin_interpolation(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        """Interpolate point values linearly across a Delaunay triangulation."""
        from scipy.interpolate import griddata
        from scipy.spatial import QhullError

        template, coords, values, grid = _point_interpolation_grid(
            inputs, params, context, "tin_interpolation", minimum_points=3
        )
        try:
            output = griddata(coords, values, grid, method="linear")
        except QhullError as exc:
            raise GISExecutionError(
                "tin_interpolation requires at least three non-collinear points"
            ) from exc
        return _interpolation_raster(template, output, params)

    def rbf_interpolation(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        """Interpolate point values with an allowlisted radial basis function."""
        from scipy.interpolate import RBFInterpolator
        from scipy.linalg import LinAlgError

        template, coords, values, grid = _point_interpolation_grid(
            inputs, params, context, "rbf_interpolation", minimum_points=3
        )
        kernel = str(params.get("kernel", "thin_plate_spline"))
        allowed_kernels = {"linear", "thin_plate_spline", "cubic"}
        if kernel not in allowed_kernels:
            raise GISExecutionError("rbf kernel is not allowlisted")
        smoothing = float(params.get("smoothing", 0))
        neighbors = params.get("neighbors")
        neighbors = None if neighbors in (None, "") else int(neighbors)
        if smoothing < 0 or (neighbors is not None and neighbors < 3):
            raise GISExecutionError("rbf smoothing/neighbors parameters are invalid")
        if coords.shape[0] > 10_000 and neighbors is None:
            raise GISExecutionError("rbf inputs above 10000 points require bounded neighbors")
        try:
            interpolator = RBFInterpolator(
                coords,
                values,
                kernel=kernel,
                smoothing=smoothing,
                neighbors=neighbors,
            )
            output = interpolator(grid)
        except (LinAlgError, ValueError) as exc:
            raise GISExecutionError(
                "rbf_interpolation could not build a stable interpolation surface"
            ) from exc
        return _interpolation_raster(template, output, params)

    def fill_sinks(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        """Fill DEM depressions with a deterministic priority-flood algorithm."""
        source = _raster(inputs, "dem", context)
        _require_single_band(source, "fill_sinks DEM")
        data = source.array[0].astype(np.float64)
        valid = np.isfinite(data)
        source_nodata = source.profile.get("nodata")
        if source_nodata is not None:
            valid &= data != float(source_nodata)
        if not np.any(valid):
            raise GISExecutionError("fill_sinks DEM contains no valid cells")
        if data.size > 2_000_000:
            raise GISExecutionError("fill_sinks DEM is too large for the local executor")
        output = data.copy()
        visited = ~valid
        queue: list[tuple[float, int, int]] = []
        height, width = data.shape
        for row in range(height):
            for col in range(width):
                if not valid[row, col]:
                    continue
                is_boundary = row in {0, height - 1} or col in {0, width - 1}
                touches_nodata = any(
                    not valid[next_row, next_col]
                    for next_row, next_col in _neighbors(row, col, height, width)
                )
                if is_boundary or touches_nodata:
                    visited[row, col] = True
                    heapq.heappush(queue, (float(output[row, col]), row, col))
        while queue:
            elevation, row, col = heapq.heappop(queue)
            for next_row, next_col in _neighbors(row, col, height, width):
                if visited[next_row, next_col]:
                    continue
                visited[next_row, next_col] = True
                output[next_row, next_col] = max(float(output[next_row, next_col]), elevation)
                heapq.heappush(
                    queue, (float(output[next_row, next_col]), next_row, next_col)
                )
        nodata = float(params.get("nodata", source_nodata if source_nodata is not None else -9999))
        output[~valid] = nodata
        return RasterData(
            output.astype(np.float32)[np.newaxis, ...],
            {**source.profile, "count": 1, "dtype": "float32", "nodata": nodata},
        )

    def flow_direction_d8(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        """Calculate ESRI-style D8 flow direction from a projected DEM."""
        source = _raster(inputs, "dem", context)
        _require_single_band(source, "flow_direction_d8 DEM")
        _require_projected(source, "flow_direction_d8 DEM")
        data = source.array[0].astype(np.float64)
        valid = np.isfinite(data)
        if source.profile.get("nodata") is not None:
            valid &= data != float(source.profile["nodata"])
        height, width = data.shape
        direction = np.full((height, width), 255, dtype=np.uint16)
        direction[valid] = 0
        best = np.zeros((height, width), dtype=np.float64)
        pixel_x = abs(float(source.profile["transform"].a))
        pixel_y = abs(float(source.profile["transform"].e))
        for row in range(height):
            for col in range(width):
                if not valid[row, col]:
                    continue
                for row_delta, col_delta, code in _D8:
                    next_row, next_col = row + row_delta, col + col_delta
                    if not (0 <= next_row < height and 0 <= next_col < width):
                        continue
                    if not valid[next_row, next_col]:
                        continue
                    distance = ((col_delta * pixel_x) ** 2 + (row_delta * pixel_y) ** 2) ** 0.5
                    slope = (data[row, col] - data[next_row, next_col]) / distance
                    if slope > best[row, col]:
                        best[row, col] = slope
                        direction[row, col] = code
        return RasterData(
            direction[np.newaxis, ...],
            {**source.profile, "count": 1, "dtype": "uint16", "nodata": 255},
        )

    def flow_accumulation(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        """Accumulate upstream cells from an ESRI-style D8 direction raster."""
        source = _raster(inputs, "flow_direction", context)
        _require_single_band(source, "flow_accumulation direction raster")
        direction = source.array[0].astype(np.int64)
        valid = direction != int(source.profile.get("nodata", 255))
        allowed = {0, *(item[2] for item in _D8)}
        if not set(np.unique(direction[valid])).issubset(allowed):
            raise GISExecutionError("flow_accumulation requires ESRI D8 direction codes")
        height, width = direction.shape
        downstream = np.full((height, width, 2), -1, dtype=np.int32)
        indegree = np.zeros((height, width), dtype=np.int32)
        offsets = {code: (row_delta, col_delta) for row_delta, col_delta, code in _D8}
        for row, col in zip(*np.where(valid), strict=True):
            code = int(direction[row, col])
            if code == 0:
                continue
            row_delta, col_delta = offsets[code]
            next_row, next_col = row + row_delta, col + col_delta
            if 0 <= next_row < height and 0 <= next_col < width and valid[next_row, next_col]:
                downstream[row, col] = (next_row, next_col)
                indegree[next_row, next_col] += 1
        from collections import deque

        queue = deque(zip(*np.where(valid & (indegree == 0)), strict=True))
        accumulation = np.ones((height, width), dtype=np.float64)
        processed = 0
        while queue:
            row, col = queue.popleft()
            processed += 1
            next_row, next_col = downstream[row, col]
            if next_row < 0:
                continue
            accumulation[next_row, next_col] += accumulation[row, col]
            indegree[next_row, next_col] -= 1
            if indegree[next_row, next_col] == 0:
                queue.append((int(next_row), int(next_col)))
        if processed != int(valid.sum()):
            raise GISExecutionError("flow direction raster contains a cycle")
        nodata = float(params.get("nodata", -9999))
        accumulation[~valid] = nodata
        return RasterData(
            accumulation.astype(np.float32)[np.newaxis, ...],
            {**source.profile, "count": 1, "dtype": "float32", "nodata": nodata},
        )

    def polygonize(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> ToolExecutionResult:
        """Convert selected raster values into a polygon artifact."""
        source = _raster(inputs, "input", context)
        _require_single_band(source, "polygonize input")
        data = source.array[0]
        valid = np.isfinite(data)
        if source.profile.get("nodata") is not None:
            valid &= data != float(source.profile["nodata"])
        selected = params.get("values")
        if selected is not None:
            if not isinstance(selected, list) or not selected:
                raise GISExecutionError("polygonize values must be a non-empty array")
            valid &= np.isin(data, [float(value) for value in selected])
        records = [
            {"geometry": geometry, "value": float(value)}
            for geometry, value in shapes(data, mask=valid, transform=source.profile["transform"])
        ]
        if not records:
            raise GISExecutionError("polygonize input contains no selected cells")
        import geopandas as gpd

        output = gpd.GeoDataFrame(records, geometry="geometry", crs=source.profile.get("crs"))
        return self._store_vector(output, node=getattr(context, "node", None), context=context)

    def statistics(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> ToolExecutionResult:
        source = _raster(inputs, "input", context)
        array = source.array.astype(float)
        payload = {
            "min": float(np.nanmin(array)),
            "max": float(np.nanmax(array)),
            "mean": float(np.nanmean(array)),
            "count": int(array.size),
        }
        artifact = (context.artifact_store or self.artifact_store).put_bytes(
            json.dumps(payload).encode(),
            project_id=context.project_id,
            workflow_run_id=context.run_id,
            node_run_id="raster.statistics",
            artifact_type="table",
            file_format="json",
            provenance={"tool_name": "raster.statistics"},
        )
        return ToolExecutionResult(
            outputs={"output": artifact.ref}, metrics=payload, provenance=artifact.provenance
        )

    def reclassify(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        source = _raster(inputs, "input", context)
        mapping = params.get("mapping", {})
        array = source.array.copy()
        for source_value, target_value in mapping.items():
            array[array == float(source_value)] = float(target_value)
        return RasterData(array, source.profile.copy())

    def mask(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        params = {
            **params,
            "crop": False,
            "nodata": params.get(
                "nodata", _raster(inputs, "input", context).profile.get("nodata", 0)
            ),
        }
        return self.clip(inputs, params, context)

    def cost_distance(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        """Compute multi-source least accumulated cost on an 8-neighbour grid."""

        source = _raster(inputs, "cost", context)
        origins = _vector(inputs, "origins", context)
        _require_single_band(source, "cost_distance cost raster")
        if origins.empty or not all(
            geometry is not None and geometry.geom_type == "Point" for geometry in origins.geometry
        ):
            raise GISExecutionError("cost_distance origins must contain point geometries")
        if origins.crs is None or source.profile.get("crs") is None or str(origins.crs) != str(
            source.profile.get("crs")
        ):
            raise GISExecutionError("cost_distance requires matching raster and origin CRS")
        grid = source.array[0].astype(float)
        nodata = source.profile.get("nodata")
        valid = np.isfinite(grid) & (grid > 0)
        if nodata is not None:
            valid &= grid != float(nodata)
        height, width = grid.shape
        transform = source.profile["transform"]
        distances = np.full((height, width), np.inf, dtype=np.float64)
        queue: list[tuple[float, int, int]] = []
        for point in origins.geometry:
            row, column = rasterio.transform.rowcol(transform, point.x, point.y)
            if 0 <= row < height and 0 <= column < width and valid[row, column]:
                distances[row, column] = 0.0
                heapq.heappush(queue, (0.0, row, column))
        if not queue:
            raise GISExecutionError("cost_distance has no origin point inside valid cost cells")
        max_cost = params.get("max_cost")
        max_cost = float(max_cost) if max_cost not in (None, "") else np.inf
        if max_cost <= 0:
            raise GISExecutionError("max_cost must be greater than zero")
        neighbour_steps = (
            (-1, -1, np.sqrt(2)), (-1, 0, 1.0), (-1, 1, np.sqrt(2)),
            (0, -1, 1.0), (0, 1, 1.0),
            (1, -1, np.sqrt(2)), (1, 0, 1.0), (1, 1, np.sqrt(2)),
        )
        while queue:
            current, row, column = heapq.heappop(queue)
            if current != distances[row, column] or current > max_cost:
                continue
            for row_delta, column_delta, length in neighbour_steps:
                next_row, next_column = row + row_delta, column + column_delta
                if not (0 <= next_row < height and 0 <= next_column < width):
                    continue
                if not valid[next_row, next_column]:
                    continue
                candidate = current + (
                    (grid[row, column] + grid[next_row, next_column]) / 2
                ) * length
                if candidate < distances[next_row, next_column] and candidate <= max_cost:
                    distances[next_row, next_column] = candidate
                    heapq.heappush(queue, (candidate, next_row, next_column))
        output_nodata = float(params.get("nodata", -9999))
        result = np.where(np.isfinite(distances), distances, output_nodata).astype(np.float32)
        profile = {
            **source.profile,
            "count": 1,
            "dtype": "float32",
            "nodata": output_nodata,
        }
        return RasterData(result[np.newaxis, ...], profile)

    def least_cost_path(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> ToolExecutionResult:
        """Trace a least-accumulated-cost path between point layers.

        The cost surface uses the same positive-cost, eight-neighbour contract
        as ``raster.cost_distance``.  Origins may contain multiple points;
        the first destination point is used as the target.  The output is a
        line artifact with the traversed cell count and accumulated cost.
        """

        source = _raster(inputs, "cost", context)
        origins = _vector(inputs, "origins", context)
        destinations = _vector(inputs, "destination", context)
        _require_single_band(source, "least_cost_path cost raster")
        if origins.empty or destinations.empty:
            raise GISExecutionError("least_cost_path requires origin and destination points")
        if not all(
            geometry is not None and geometry.geom_type == "Point"
            for geometry in origins.geometry
        ):
            raise GISExecutionError("least_cost_path origins must contain point geometries")
        if not all(
            geometry is not None and geometry.geom_type == "Point"
            for geometry in destinations.geometry
        ):
            raise GISExecutionError("least_cost_path destination must contain point geometries")
        raster_crs = source.profile.get("crs")
        if (
            origins.crs is None
            or destinations.crs is None
            or not _crs_equal(origins.crs, destinations.crs)
        ):
            raise GISExecutionError("least_cost_path vector inputs must have matching CRS")
        if not _crs_equal(origins.crs, raster_crs):
            raise GISExecutionError("least_cost_path raster and vector CRS must match")
        grid = source.array[0].astype(float)
        nodata = source.profile.get("nodata")
        valid = np.isfinite(grid) & (grid > 0)
        if nodata is not None:
            valid &= grid != float(nodata)
        height, width = grid.shape
        transform = source.profile["transform"]

        def snap(point: Any) -> tuple[int, int]:
            row, column = rasterio.transform.rowcol(transform, point.x, point.y)
            if not (0 <= row < height and 0 <= column < width and valid[row, column]):
                raise GISExecutionError("least_cost_path point must fall inside a valid cost cell")
            return int(row), int(column)

        origin_cells = [snap(point) for point in origins.geometry]
        target = snap(destinations.geometry.iloc[0])
        distances = np.full((height, width), np.inf, dtype=np.float64)
        predecessor = np.full((height, width, 2), -1, dtype=np.int32)
        queue: list[tuple[float, int, int]] = []
        for row, column in origin_cells:
            if distances[row, column] != 0:
                distances[row, column] = 0.0
                heapq.heappush(queue, (0.0, row, column))
        max_cost = params.get("max_cost")
        max_cost = float(max_cost) if max_cost not in (None, "") else np.inf
        if max_cost <= 0:
            raise GISExecutionError("max_cost must be greater than zero")
        neighbour_steps = (
            (-1, -1, np.sqrt(2)), (-1, 0, 1.0), (-1, 1, np.sqrt(2)),
            (0, -1, 1.0), (0, 1, 1.0),
            (1, -1, np.sqrt(2)), (1, 0, 1.0), (1, 1, np.sqrt(2)),
        )
        while queue:
            current, row, column = heapq.heappop(queue)
            if current != distances[row, column] or current > max_cost:
                continue
            if (row, column) == target:
                break
            for row_delta, column_delta, length in neighbour_steps:
                next_row, next_column = row + row_delta, column + column_delta
                if not (0 <= next_row < height and 0 <= next_column < width):
                    continue
                if not valid[next_row, next_column]:
                    continue
                candidate = current + (
                    (grid[row, column] + grid[next_row, next_column]) / 2
                ) * length
                if candidate < distances[next_row, next_column] and candidate <= max_cost:
                    distances[next_row, next_column] = candidate
                    predecessor[next_row, next_column] = (row, column)
                    heapq.heappush(queue, (candidate, next_row, next_column))
        if not np.isfinite(distances[target]):
            raise GISExecutionError("least_cost_path could not reach destination within max_cost")
        path: list[tuple[int, int]] = [target]
        while path[-1] not in origin_cells:
            previous = predecessor[path[-1][0], path[-1][1]]
            if int(previous[0]) < 0:
                raise GISExecutionError("least_cost_path predecessor chain is incomplete")
            path.append((int(previous[0]), int(previous[1])))
        path.reverse()
        coordinates = [
            tuple(
                float(value)
                for value in rasterio.transform.xy(transform, row, column, offset="center")
            )
            for row, column in path
        ]
        if len(coordinates) < 2:
            raise GISExecutionError(
                "least_cost_path origin and destination must be different cells"
            )
        import geopandas as gpd
        from shapely.geometry import LineString

        output = gpd.GeoDataFrame(
            {"total_cost": [float(distances[target])], "cell_count": [len(path)]},
            geometry=[LineString(coordinates)],
            crs=origins.crs,
        )
        return self._store_vector(
            output,
            node=getattr(context, "node", None),
            context=context,
            tool_name="raster.least_cost_path",
        )

    def kernel_density(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        """Create a Gaussian kernel density surface from projected points."""

        template = _raster(inputs, "template", context)
        points = _vector(inputs, "points", context)
        _require_single_band(template, "kernel_density template raster")
        _require_projected(template, "kernel_density template raster")
        if (
            points.empty
            or points.crs is None
            or not _crs_equal(points.crs, template.profile.get("crs"))
        ):
            raise GISExecutionError("kernel_density requires non-empty points with matching CRS")
        if not all(
            geometry is not None and geometry.geom_type == "Point" for geometry in points.geometry
        ):
            raise GISExecutionError("kernel_density only accepts point geometries")
        bandwidth = float(params.get("bandwidth", 100.0))
        if bandwidth <= 0:
            raise GISExecutionError("kernel_density bandwidth must be greater than zero")
        weight_field = params.get("weight_field")
        if weight_field:
            if str(weight_field) not in points.columns:
                raise GISExecutionError("kernel_density weight_field does not exist")
            weights = points[str(weight_field)].astype(float).to_numpy()
            if not np.isfinite(weights).all() or np.any(weights < 0):
                raise GISExecutionError("kernel_density weights must be finite and non-negative")
        else:
            weights = np.ones(len(points), dtype=float)
        coords = np.asarray([(geometry.x, geometry.y) for geometry in points.geometry], dtype=float)
        height, width = int(template.profile["height"]), int(template.profile["width"])
        if height * width > 2_000_000:
            raise GISExecutionError("kernel_density template is too large for the local executor")
        rows, cols = np.indices((height, width))
        xs, ys = rasterio.transform.xy(template.profile["transform"], rows, cols, offset="center")
        grid = np.column_stack((np.asarray(xs).ravel(), np.asarray(ys).ravel()))
        output = np.zeros(len(grid), dtype=float)
        normalizer = 2.0 * np.pi * bandwidth * bandwidth
        for start in range(0, len(grid), 4096):
            chunk = grid[start : start + 4096]
            squared = ((chunk[:, None, :] - coords[None, :, :]) ** 2).sum(axis=2)
            output[start : start + len(chunk)] = (
                np.exp(-0.5 * squared / (bandwidth * bandwidth)) * weights[None, :]
            ).sum(axis=1) / normalizer
        return RasterData(
            output.reshape(height, width).astype(np.float32)[np.newaxis, ...],
            {
                **template.profile,
                "count": 1,
                "dtype": "float32",
                "nodata": float(params.get("nodata", -9999.0)),
            },
        )

    def kriging_interpolation(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> RasterData:
        """Ordinary kriging with a bounded, deterministic variogram model."""

        from scipy.spatial.distance import cdist

        template, coords, values, grid = _point_interpolation_grid(
            inputs, params, context, "kriging_interpolation", minimum_points=3
        )
        if len(coords) > 500:
            raise GISExecutionError("kriging_interpolation accepts at most 500 points")
        if len(grid) > 500_000:
            raise GISExecutionError(
                "kriging_interpolation template is too large for the local executor"
            )
        model = str(params.get("variogram", "spherical"))
        if model not in {"spherical", "exponential", "gaussian"}:
            raise GISExecutionError("kriging variogram is not allowlisted")
        pairwise = cdist(coords, coords)
        range_value = float(params.get("range", 0.0) or 0.0)
        if range_value <= 0:
            nonzero = pairwise[pairwise > 0]
            range_value = float(np.median(nonzero)) if nonzero.size else 1.0
        sill = float(params.get("sill", np.var(values)))
        nugget = float(params.get("nugget", 0.0))
        neighbors = params.get("neighbors")
        neighbors = min(len(coords), int(neighbors)) if neighbors not in (None, "") else len(coords)
        if range_value <= 0 or sill <= 0 or nugget < 0 or neighbors < 3:
            raise GISExecutionError("kriging range/sill/nugget/neighbors parameters are invalid")

        def variogram(distance: np.ndarray) -> np.ndarray:
            scaled = np.asarray(distance, dtype=float) / range_value
            if model == "spherical":
                base = np.where(scaled < 1, 1.5 * scaled - 0.5 * scaled**3, 1.0)
            elif model == "exponential":
                base = 1.0 - np.exp(-3.0 * scaled)
            else:
                base = 1.0 - np.exp(-3.0 * scaled**2)
            return nugget + sill * base

        output = np.full(len(grid), np.nan, dtype=float)
        for start in range(0, len(grid), 1024):
            chunk = grid[start : start + 1024]
            distances_to_samples = cdist(chunk, coords)
            for offset, distances in enumerate(distances_to_samples):
                exact = np.flatnonzero(distances == 0)
                if exact.size:
                    output[start + offset] = float(values[exact[0]])
                    continue
                selected = np.argsort(distances)[:neighbors]
                sample_distances = pairwise[np.ix_(selected, selected)]
                matrix_size = len(selected)
                matrix = np.empty((matrix_size + 1, matrix_size + 1), dtype=float)
                matrix[:-1, :-1] = variogram(sample_distances)
                np.fill_diagonal(matrix[:-1, :-1], 0.0)
                matrix[:-1, -1] = 1.0
                matrix[-1, :-1] = 1.0
                matrix[-1, -1] = 0.0
                rhs = np.append(variogram(distances[selected]), 1.0)
                try:
                    solution = np.linalg.solve(matrix, rhs)
                except np.linalg.LinAlgError:
                    solution = np.linalg.lstsq(matrix, rhs, rcond=None)[0]
                output[start + offset] = float(np.dot(solution[:-1], values[selected]))
        return _interpolation_raster(template, output, params)

    def _resampling(self, value: str) -> Resampling:
        try:
            return self.RESAMPLING[value]
        except KeyError as exc:
            raise GISExecutionError("resampling method is not allowlisted") from exc

    def _store(
        self, raster: RasterData, node: ExecutableNode, context: ExecutionContext
    ) -> ToolExecutionResult:
        with MemoryFile() as memory:
            with memory.open(**raster.profile) as dataset:
                dataset.write(raster.array)
            content = memory.read()
        metadata = raster.metadata.model_dump()
        artifact = (context.artifact_store or self.artifact_store).put_bytes(
            content,
            project_id=context.project_id,
            workflow_run_id=context.run_id,
            node_run_id=node.node.id,
            artifact_type="raster",
            file_format="tif",
            metadata=metadata,
            provenance={
                "workflow_id": context.workflow_id,
                "tool_name": node.node.tool_name,
                "tool_version": node.node.tool_version,
                "project_id": context.project_id,
            },
        )
        if context.data_catalog is not None and hasattr(context.data_catalog, "put"):
            context.data_catalog.put(artifact.ref.id, raster)
        artifact.ref.crs = metadata.get("crs")
        artifact.ref.bbox = metadata.get("bbox")
        return ToolExecutionResult(
            outputs={"output": artifact.ref},
            metrics={
                "width": raster.profile["width"],
                "height": raster.profile["height"],
                "nodata": raster.profile.get("nodata"),
            },
            provenance=artifact.provenance,
        )

    def _store_vector(
        self,
        frame: Any,
        node: ExecutableNode | None,
        context: ExecutionContext,
        *,
        tool_name: str = "raster.zonal_statistics",
    ) -> ToolExecutionResult:
        try:
            import geopandas as gpd
        except ImportError as exc:  # pragma: no cover - runtime dependency probe.
            raise GISExecutionError("GeoPandas is required for vector output") from exc
        if not isinstance(frame, gpd.GeoDataFrame):
            raise GISExecutionError("zonal_statistics did not return a GeoDataFrame")
        content = frame.to_json().encode()
        store = context.artifact_store or self.artifact_store
        node_id = node.node.id if node is not None else tool_name.split(".")[-1]
        artifact = store.put_bytes(
            content,
            project_id=context.project_id,
            workflow_run_id=context.run_id,
            node_run_id=node_id,
            artifact_type="vector",
            file_format="geojson",
            metadata={"feature_count": len(frame)},
            provenance={
                "workflow_id": context.workflow_id,
                "tool_name": tool_name,
                "project_id": context.project_id,
            },
        )
        if context.data_catalog is not None and hasattr(context.data_catalog, "put"):
            context.data_catalog.put(artifact.ref.id, frame)
        artifact.ref.geometry_type = (
            str(frame.geometry.geom_type.mode().iloc[0]) if not frame.empty else None
        )
        artifact.ref.crs = frame.crs.to_string() if frame.crs else None
        artifact.ref.bbox = frame.total_bounds.tolist() if not frame.empty else None
        return ToolExecutionResult(
            outputs={"output": artifact.ref},
            metrics={"feature_count": len(frame)},
            provenance=artifact.provenance,
        )


def _raster(inputs: dict[str, Any], key: str, context: ExecutionContext) -> RasterData:
    value = inputs.get(key)
    if isinstance(value, RasterData):
        return value
    if isinstance(value, ArtifactRef) and context.data_catalog is not None:
        return context.data_catalog.get(value.id)
    if isinstance(value, str) and context.data_catalog is not None:
        return context.data_catalog.get(value)
    raise GISExecutionError(f"raster input is not available: {key}")


def _point_interpolation_grid(
    inputs: dict[str, Any],
    params: dict[str, Any],
    context: ExecutionContext,
    algorithm: str,
    *,
    minimum_points: int = 1,
) -> tuple[RasterData, np.ndarray, np.ndarray, np.ndarray]:
    template = _raster(inputs, "template", context)
    points = _vector(inputs, "points", context)
    _require_single_band(template, f"{algorithm} template raster")
    _require_projected(template, f"{algorithm} template raster")
    if points.empty:
        raise GISExecutionError(f"{algorithm} requires point features")
    if points.crs is None or not _crs_equal(points.crs, template.profile.get("crs")):
        raise GISExecutionError(f"{algorithm} requires matching projected CRS")
    if not all(
        geometry.geom_type == "Point" for geometry in points.geometry if geometry is not None
    ):
        raise GISExecutionError(f"{algorithm} only accepts point geometries")
    field = str(params.get("value_field", ""))
    if not field or field not in points.columns:
        raise GISExecutionError(f"{algorithm} requires an existing value_field")
    try:
        values = points[field].astype(float).to_numpy()
    except (TypeError, ValueError) as exc:
        raise GISExecutionError(f"{algorithm} value_field must be numeric") from exc
    valid = np.isfinite(values) & points.geometry.notna().to_numpy()
    if int(valid.sum()) < minimum_points:
        raise GISExecutionError(f"{algorithm} requires at least {minimum_points} valid points")
    coords = np.array(
        [
            (geometry.x, geometry.y)
            for geometry, ok in zip(points.geometry, valid, strict=True)
            if ok
        ],
        dtype=np.float64,
    )
    values = values[valid]
    height, width = int(template.profile["height"]), int(template.profile["width"])
    if height * width > 2_000_000:
        raise GISExecutionError(f"{algorithm} template is too large for the local executor")
    rows, cols = np.indices((height, width))
    xs, ys = rasterio.transform.xy(template.profile["transform"], rows, cols, offset="center")
    grid = np.column_stack((np.asarray(xs).ravel(), np.asarray(ys).ravel()))
    return template, coords, values, grid


def _interpolation_raster(
    template: RasterData, output: np.ndarray, params: dict[str, Any]
) -> RasterData:
    nodata = float(params.get("nodata", -9999.0))
    height, width = int(template.profile["height"]), int(template.profile["width"])
    array = np.asarray(output, dtype=np.float64).reshape(height, width)
    array = np.where(np.isfinite(array), array, nodata).astype(np.float32)
    return RasterData(
        array[np.newaxis, ...],
        {**template.profile, "count": 1, "dtype": "float32", "nodata": nodata},
    )


_D8 = (
    (0, 1, 1),
    (1, 1, 2),
    (1, 0, 4),
    (1, -1, 8),
    (0, -1, 16),
    (-1, -1, 32),
    (-1, 0, 64),
    (-1, 1, 128),
)


def _neighbors(row: int, col: int, height: int, width: int):
    for row_delta, col_delta, _code in _D8:
        next_row, next_col = row + row_delta, col + col_delta
        if 0 <= next_row < height and 0 <= next_col < width:
            yield next_row, next_col


def _require_single_band(source: RasterData, label: str) -> None:
    if source.profile.get("count", source.array.shape[0]) != 1 or source.array.shape[0] != 1:
        raise GISExecutionError(f"{label} must contain exactly one band")


def _require_projected(source: RasterData, label: str) -> None:
    crs = source.profile.get("crs")
    try:
        parsed = CRS.from_user_input(crs) if crs else None
    except Exception as exc:  # pragma: no cover - defensive CRS parser boundary.
        raise GISExecutionError(f"{label} has an invalid CRS") from exc
    if parsed is None or not parsed.is_projected:
        raise GISExecutionError(f"{label} requires a projected CRS with linear units")


def _crs_equal(left: Any, right: Any) -> bool:
    if left is None or right is None:
        return left is right
    try:
        return CRS.from_user_input(left) == CRS.from_user_input(right)
    except Exception:
        return str(left) == str(right)


def _vector(inputs: dict[str, Any], key: str, context: ExecutionContext) -> Any:
    value = inputs.get(key)
    try:
        import geopandas as gpd
    except ImportError as exc:  # pragma: no cover - runtime dependency probe.
        raise GISExecutionError("GeoPandas is required for vector input") from exc
    if isinstance(value, gpd.GeoDataFrame):
        return value
    if isinstance(value, ArtifactRef) and context.data_catalog is not None:
        return context.data_catalog.get(value.id)
    if isinstance(value, str) and context.data_catalog is not None:
        return context.data_catalog.get(value)
    raise GISExecutionError(f"vector input is not available: {key}")


def _safe_raster_expression(expression: str, bands: np.ndarray) -> np.ndarray:
    if not expression or len(expression) > 500:
        raise GISExecutionError("raster expression is empty or too long")
    tree = ast.parse(expression, mode="eval")
    return _eval_node(tree.body, bands)


def _eval_node(node: ast.AST, bands: np.ndarray) -> Any:
    if isinstance(node, ast.Name) and node.id.startswith("band"):
        index = int(node.id[4:]) - 1
        if index < 0 or index >= bands.shape[0]:
            raise GISExecutionError("raster band is not available")
        return bands[index]
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float, bool)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in {
        ast.Add,
        ast.Sub,
        ast.Mult,
        ast.Div,
        ast.Pow,
    }:
        operations = {
            ast.Add: operator.add,
            ast.Sub: operator.sub,
            ast.Mult: operator.mul,
            ast.Div: operator.truediv,
            ast.Pow: operator.pow,
        }
        return operations[type(node.op)](
            _eval_node(node.left, bands), _eval_node(node.right, bands)
        )
    if (
        isinstance(node, ast.Compare)
        and len(node.ops) == 1
        and type(node.ops[0]) in {ast.Gt, ast.GtE, ast.Lt, ast.LtE, ast.Eq, ast.NotEq}
    ):
        operations = {
            ast.Gt: operator.gt,
            ast.GtE: operator.ge,
            ast.Lt: operator.lt,
            ast.LtE: operator.le,
            ast.Eq: operator.eq,
            ast.NotEq: operator.ne,
        }
        return operations[type(node.ops[0])](
            _eval_node(node.left, bands), _eval_node(node.comparators[0], bands)
        )
    if isinstance(node, ast.UnaryOp) and type(node.op) in {ast.USub, ast.UAdd}:
        return (
            operator.neg(_eval_node(node.operand, bands))
            if isinstance(node.op, ast.USub)
            else _eval_node(node.operand, bands)
        )
    raise GISExecutionError("raster expression contains a non-allowlisted syntax")


def build_raster_handler(artifact_store: ArtifactStore | None = None) -> RasterioToolAdapter:
    return RasterioToolAdapter(artifact_store)
