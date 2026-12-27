"""Stable semantic style metadata for governed project layers.

The layer API must describe what a layer means without exposing physical
storage details.  This module is deliberately deterministic: a caller cannot
turn an arbitrary point layer into a hazard layer merely by supplying a
client-side feature key, and earthquake names are checked before the legacy
``deposits`` fallback.
"""

from __future__ import annotations

from typing import Any, Literal

LayerStyleKey = Literal[
    "hazards",
    "earthquakes",
    "roads",
    "waterways",
    "boundary",
    "faults",
    "result",
    "gold_deposits",
    "generic",
]

_STYLE_KEYS = {
    "hazards",
    "earthquakes",
    "roads",
    "waterways",
    "boundary",
    "faults",
    "result",
    "gold_deposits",
    "generic",
}


def _text(*values: Any) -> str:
    return " ".join(str(value or "") for value in values).lower()


def resolve_layer_style_key(
    *,
    layer_id: str,
    name: str,
    category: str | None = None,
    geometry_type: str | None = None,
    feature_key: str | None = None,
    explicit_style_key: str | None = None,
    is_ai: bool = False,
) -> LayerStyleKey:
    """Resolve a layer to a stable semantic style key.

    Priority is explicit server metadata, business name/category, geometry,
    then a safe generic fallback.  The earthquake branch intentionally comes
    before the historical ``deposits`` point fallback.
    """

    if explicit_style_key in _STYLE_KEYS:
        return explicit_style_key  # type: ignore[return-value]
    text = _text(layer_id, name, category)
    if is_ai or feature_key == "prediction":
        return "result"
    if "earthquake" in text or "地震" in text:
        return "earthquakes"
    if "gold" in text or "金矿" in text or "找矿" in text or feature_key == "gold_deposits":
        return "gold_deposits"
    if (
        "hazard" in text
        or "隐患" in text
        or "滑坡" in text
        or "地质灾害" in text
        or feature_key == "deposits"
    ):
        return "hazards"
    if "road" in text or "道路" in text or "交通" in text:
        return "roads"
    if "water" in text or "水系" in text or "河流" in text:
        return "waterways"
    if "fault" in text or "断层" in text or feature_key == "faults":
        return "faults"
    if "boundary" in text or "边界" in text or "行政" in text or feature_key == "boundary":
        return "boundary"
    # Geometry is a fallback only.  A point without semantic evidence must
    # remain generic instead of being presented as a hazard observation.
    if geometry_type and str(geometry_type).lower() in {"polygon", "multipolygon"}:
        return "generic"
    return "generic"


def style_config(style_key: LayerStyleKey, *, layer_type: str = "vector") -> dict[str, Any]:
    """Return the field/palette contract consumed by the map and legend."""

    if layer_type == "raster":
        return {"kind": "raster", "opacity_default": 0.45}
    if style_key == "hazards":
        return {
            "kind": "categorical",
            "field": "danger_level",
            "domain": ["小型", "中型", "大型", "低", "中", "高", "未知"],
            "palette": {
                "小型": "#22C55E",
                "低": "#22C55E",
                "中型": "#F59E0B",
                "中": "#F59E0B",
                "大型": "#EF4444",
                "高": "#EF4444",
                "未知": "#94A3B8",
            },
            "unknown_color": "#94A3B8",
        }
    if style_key == "earthquakes":
        return {
            "kind": "proportional_point",
            "field": "magnitude",
            "palette": {"default": "#A855F7", "outline": "#F3E8FF"},
            "radius": {"min": 4, "max": 11, "multiplier": 1.2},
        }
    if style_key == "gold_deposits":
        return {
            "kind": "categorical_point",
            "field": "dev_stat",
            "palette": {"default": "#F59E0B", "outline": "#FFF7ED"},
            "radius": 7,
        }
    if style_key == "roads":
        return {"kind": "categorical_line", "field": "highway", "unknown_color": "#CBD5E1"}
    if style_key == "waterways":
        return {"kind": "line", "field": "waterway", "color": "#22D3EE"}
    if style_key == "boundary":
        return {"kind": "boundary", "color": "#F8FAFC", "line_dash": [7, 5]}
    if style_key == "faults":
        return {"kind": "line", "color": "#FB7185", "line_dash": [10, 7]}
    if style_key == "result":
        return {"kind": "analysis_result", "color": "#C084FC"}
    return {"kind": "generic", "color": "#60A5FA"}


def raster_style_metadata(name: str, layer_id: str) -> tuple[str, dict[str, Any]]:
    """Return a stable raster ramp name and legend configuration."""

    text = _text(name, layer_id)
    if "slope" in text or "坡度" in text:
        return "slope", {"unit": "degree", "min": 0, "max": 90, "field": "band_1"}
    if "aspect" in text or "坡向" in text:
        return "aspect", {"unit": "degree", "min": 0, "max": 360, "field": "band_1"}
    if "relief" in text or "起伏" in text:
        return "relief", {"unit": "m", "field": "band_1"}
    return "elevation", {"unit": "m", "field": "band_1"}


def build_style_metadata(
    *,
    layer_id: str,
    name: str,
    category: str | None,
    layer_type: str,
    geometry_type: str | None,
    feature_key: str | None,
    explicit_style_key: str | None,
    is_ai: bool,
    metadata: dict[str, Any],
    asset_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the public, storage-safe layer display metadata."""

    if layer_type == "raster":
        ramp, legend = raster_style_metadata(name, layer_id)
        statistics = dict((asset_metadata or {}).get("raster_statistics") or {})
        if statistics:
            legend.update(statistics)
        style_key: LayerStyleKey = "generic"
        config = style_config(style_key, layer_type="raster")
        data_status = "ready" if asset_metadata else "unbound"
        source_ref = (
            f"data_asset:{metadata['asset_id']}" if metadata.get("asset_id") else None
        )
        return {
            "style_key": style_key,
            "style_config": config,
            "legend_config": legend,
            "raster_statistics": statistics or None,
            "color_ramp": ramp,
            "data_status": data_status,
            "source_ref": source_ref,
        }

    key = resolve_layer_style_key(
        layer_id=layer_id,
        name=name,
        category=category,
        geometry_type=geometry_type,
        feature_key=feature_key,
        explicit_style_key=explicit_style_key,
        is_ai=is_ai,
    )
    return {
        "style_key": key,
        "style_config": style_config(key),
        "legend_config": {"label": key},
        "raster_statistics": None,
        "color_ramp": None,
        "data_status": (
            "ready" if metadata.get("feature_endpoint") or metadata.get("table") else "unbound"
        ),
        "source_ref": (
            f"data_source:{metadata['data_source_id']}"
            if metadata.get("data_source_id")
            else None
        ),
    }
