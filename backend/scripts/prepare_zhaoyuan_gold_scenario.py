# ruff: noqa: E402, E501

"""Download and prepare the real Zhaoyuan gold-targeting scenario dataset.

The script deliberately keeps source data and derived display data separate:

* USGS MRDS supplies mineral occurrence points around Jiaodong;
* Nominatim/OSM supplies the Zhaoyuan boundary;
* Overpass/OSM supplies major roads and waterways;
* the AWS Terrain SRTM open-data tile supplies elevation.

It is idempotent and writes a manifest with source URLs, checksums, CRS and
feature counts.  No synthetic features are created.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import ssl
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.mask import mask as raster_mask
from rasterio.transform import from_origin
from rasterio.warp import Resampling, calculate_default_transform, reproject
from scipy.ndimage import maximum_filter, minimum_filter
from shapely.geometry import LineString, Point, mapping, shape

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCENARIO_ID = "shandong_zhaoyuan_gold_targeting"
ROOT = PROJECT_ROOT / "data" / SCENARIO_ID
RAW = ROOT / "raw"
PROCESSED = ROOT / "processed"
METADATA = ROOT / "metadata"
USER_AGENT = "QCopilot/1.0 (real scenario data preparation; contact project owner)"
MRDS_URL = (
    "https://energy.usgs.gov/arcgis/rest/services/Hosted/"
    "Mineral_Resource_Data_System/FeatureServer/0"
)
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OVERPASS_ENDPOINTS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)
SRTM_URL = "https://s3.amazonaws.com/elevation-tiles-prod/skadi/N37/N37E120.hgt.gz"
ACTIVE_FAULT_URL = "https://ggfw.sddzj.gov.cn/api/transfer/activeFault/getAllList"
GEOLOGY_KNOWLEDGE_URL = "https://xbdz.net.cn/cn/article/pdf/preview/10.12401/j.nwg.2025002.pdf"


def _http_json(
    url: str,
    *,
    method: str = "GET",
    body: bytes | None = None,
    timeout: int = 180,
    insecure_tls: bool = False,
) -> Any:
    request = Request(url, data=body, method=method, headers={"User-Agent": USER_AGENT})
    context = ssl._create_unverified_context() if insecure_tls else None  # noqa: S323 - compatibility for fixed public Overpass endpoints
    with urlopen(request, timeout=timeout, context=context) as response:  # noqa: S310 - fixed public source URLs
        return json.loads(response.read().decode("utf-8"))


def _download(url: str, path: Path, *, timeout: int = 300) -> None:
    if path.exists() and path.stat().st_size > 0:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    request = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(request, timeout=timeout) as response:  # noqa: S310 - fixed public source URLs
        path.write_bytes(response.read())


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _feature_collection(features: list[dict[str, Any]]) -> dict[str, Any]:
    return {"type": "FeatureCollection", "features": features}


def _download_mrds(
    boundary_geometry: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], int]:
    raw_path = RAW / "mrds" / "mrds_jiaodong_bbox.geojson"
    params = urlencode(
        {
            "where": "1=1",
            "geometry": "119.5,36.5,121.5,37.8",
            "geometryType": "esriGeometryEnvelope",
            "inSR": "4326",
            "spatialRel": "esriSpatialRelIntersects",
            "outFields": "dep_id,site_name,dev_stat,code_list,grade",
            "returnGeometry": "true",
            "outSR": "4326",
            "f": "geojson",
        }
    )
    if raw_path.exists() and raw_path.stat().st_size > 100:
        document = json.loads(raw_path.read_text(encoding="utf-8"))
    else:
        document = _http_json(f"{MRDS_URL}/query?{params}")
        _write_json(raw_path, document)
    regional_gold = []
    for feature in document.get("features", []):
        properties = feature.get("properties") or {}
        commodity = str(properties.get("code_list") or "").upper()
        name = str(properties.get("site_name") or "")
        if "AU" in commodity or "GOLD" in name.upper() or "金" in name:
            regional_gold.append(feature)
    gold = (
        [
            feature
            for feature in regional_gold
            if shape(boundary_geometry).covers(Point(*(feature["geometry"]["coordinates"])))
        ]
        if boundary_geometry
        else regional_gold
    )
    deposits_path = PROCESSED / "deposits" / "zhaoyuan_gold_deposits.geojson"
    _write_json(deposits_path, _feature_collection(gold))
    csv_path = PROCESSED / "deposits" / "zhaoyuan_gold_deposits.csv"
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(
            stream,
            fieldnames=["dep_id", "site_name", "dev_stat", "code_list", "grade", "longitude", "latitude"],
        )
        writer.writeheader()
        for feature in gold:
            properties = feature.get("properties") or {}
            coordinates = (feature.get("geometry") or {}).get("coordinates") or [None, None]
            writer.writerow(
                {
                    "dep_id": properties.get("dep_id"),
                    "site_name": properties.get("site_name"),
                    "dev_stat": properties.get("dev_stat"),
                    "code_list": properties.get("code_list"),
                    "grade": properties.get("grade"),
                    "longitude": coordinates[0],
                    "latitude": coordinates[1],
                }
            )
    return document, gold, len(regional_gold)


def _download_boundary() -> tuple[dict[str, Any], dict[str, Any]]:
    raw_path = RAW / "context" / "zhaoyuan_nominatim.json"
    query = urlencode(
        {
            "format": "jsonv2",
            "limit": 1,
            "q": "Zhaoyuan City, Shandong, China",
            "polygon_geojson": 1,
        }
    )
    results = _http_json(f"{NOMINATIM_URL}?{query}")
    if not results or not results[0].get("geojson"):
        raise RuntimeError("Nominatim did not return a polygon for Zhaoyuan City")
    _write_json(raw_path, results)
    result = results[0]
    boundary = {
        "type": "Feature",
        "properties": {
            "name": result.get("display_name"),
            "osm_type": result.get("osm_type"),
            "osm_id": result.get("osm_id"),
            "source": "Nominatim/OpenStreetMap",
        },
        "geometry": result["geojson"],
    }
    boundary_path = PROCESSED / "context" / "zhaoyuan_boundary.geojson"
    _write_json(boundary_path, _feature_collection([boundary]))
    return result, boundary


def _overpass_geojson(query: str, raw_name: str, *, keep_tags: tuple[str, ...]) -> dict[str, Any]:
    raw_path = RAW / "osm" / raw_name
    if raw_path.exists() and raw_path.stat().st_size > 100:
        response = json.loads(raw_path.read_text(encoding="utf-8"))
        features: list[dict[str, Any]] = []
        for element in response.get("elements", []):
            geometry = element.get("geometry") or []
            coordinates = [[point.get("lon"), point.get("lat")] for point in geometry]
            if len(coordinates) < 2:
                continue
            tags = element.get("tags") or {}
            properties: dict[str, Any] = {"osm_id": element.get("id"), "source": "OpenStreetMap"}
            for key in keep_tags:
                if tags.get(key) is not None:
                    properties[key] = tags[key]
            properties["tags"] = tags
            features.append(
                {
                    "type": "Feature",
                    "properties": properties,
                    "geometry": {"type": "LineString", "coordinates": coordinates},
                }
            )
        return _feature_collection(features)
    last_error: Exception | None = None
    for endpoint in OVERPASS_ENDPOINTS:
        try:
            completed = subprocess.run(
                [
                    "curl.exe",
                    "-k",
                    "-L",
                    "--fail",
                    "--max-time",
                    "240",
                    "--data-urlencode",
                    f"data={query}",
                    endpoint,
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            if completed.returncode != 0:
                raise RuntimeError(completed.stderr.strip() or f"curl exit {completed.returncode}")
            response = json.loads(completed.stdout)
            _write_json(RAW / "osm" / raw_name, response)
            break
        except Exception as exc:  # pragma: no cover - source availability varies
            last_error = exc
            time.sleep(2)
    else:
        raise RuntimeError(f"all Overpass endpoints failed: {last_error}") from last_error
    features: list[dict[str, Any]] = []
    for element in response.get("elements", []):
        geometry = element.get("geometry") or []
        coordinates = [[point.get("lon"), point.get("lat")] for point in geometry]
        if len(coordinates) < 2:
            continue
        tags = element.get("tags") or {}
        properties: dict[str, Any] = {"osm_id": element.get("id"), "source": "OpenStreetMap"}
        for key in keep_tags:
            if tags.get(key) is not None:
                properties[key] = tags[key]
        properties["tags"] = tags
        features.append(
            {
                "type": "Feature",
                "properties": properties,
                "geometry": {"type": "LineString", "coordinates": coordinates},
            }
        )
    return _feature_collection(features)


def _download_osm() -> tuple[dict[str, Any], dict[str, Any]]:
    area = 3605654933
    roads_query = (
        f"[out:json][timeout:180];way(area:{area})[highway~\"motorway|trunk|primary|secondary|tertiary\"];out tags geom;"
    )
    waterways_query = f"[out:json][timeout:180];way(area:{area})[waterway];out tags geom;"
    roads = _overpass_geojson(roads_query, "zhaoyuan_major_roads.json", keep_tags=("name", "highway"))
    waterways = _overpass_geojson(waterways_query, "zhaoyuan_waterways.json", keep_tags=("name", "waterway"))
    _write_json(PROCESSED / "context" / "zhaoyuan_major_roads.geojson", roads)
    _write_json(PROCESSED / "context" / "zhaoyuan_waterways.geojson", waterways)
    return roads, waterways


def _download_active_faults(boundary: dict[str, Any]) -> dict[str, Any]:
    """Download and clip the public Shandong active-fault service to Zhaoyuan.

    The service returns the source polylines as nested coordinate arrays.  The
    processed file is only a geometric intersection with the authoritative
    Zhaoyuan boundary; no line is invented or extrapolated.
    """
    raw_path = RAW / "faults" / "shandong_active_faults.json"
    if raw_path.exists() and raw_path.stat().st_size > 100:
        response = json.loads(raw_path.read_text(encoding="utf-8"))
    else:
        response = _http_json(ACTIVE_FAULT_URL, timeout=180)
        _write_json(raw_path, response)

    boundary_shape = shape(boundary["geometry"])
    features: list[dict[str, Any]] = []
    for record in response.get("data", []):
        for segment_index, segment in enumerate(record.get("geom") or []):
            points = [
                (float(point[0]), float(point[1]))
                for point in segment
                if isinstance(point, (list, tuple)) and len(point) >= 2
            ]
            if len(points) < 2:
                continue
            clipped = LineString(points).intersection(boundary_shape)
            if clipped.is_empty:
                continue
            geometries = (
                [clipped]
                if clipped.geom_type == "LineString"
                else [item for item in clipped.geoms if item.geom_type == "LineString"]
            )
            for part_index, geometry in enumerate(geometries):
                if geometry.is_empty or len(geometry.coords) < 2:
                    continue
                properties = {
                    "source_id": str(record.get("id") or ""),
                    "shap_id": str(record.get("shapId") or ""),
                    "object_id": str(record.get("objectId") or ""),
                    "fault_name": record.get("faultName") or None,
                    "fault_quality": record.get("faultQuality") or None,
                    "fracture_quality": record.get("fractureQuality") or None,
                    "active_time": record.get("activeTime") or None,
                    "latest_active": record.get("latestActive") or None,
                    "active_basis": record.get("activeBasis") or None,
                    "trend": record.get("trend") or None,
                    "fault_type": record.get("faultType") or None,
                    "source_shape_length": float(record["shapeLeng"])
                    if record.get("shapeLeng") not in (None, "")
                    else None,
                    "segment_index": segment_index,
                    "part_index": part_index,
                    "source": ACTIVE_FAULT_URL,
                }
                features.append(
                    {
                        "type": "Feature",
                        "properties": properties,
                        "geometry": mapping(geometry),
                    }
                )

    processed = _feature_collection(features)
    _write_json(PROCESSED / "context" / "zhaoyuan_active_faults.geojson", processed)
    return {
        "source_url": ACTIVE_FAULT_URL,
        "raw_response": str(raw_path.relative_to(ROOT)),
        "processed": "processed/context/zhaoyuan_active_faults.geojson",
        "regional_source_count": len(response.get("data", [])),
        "zhaoyuan_feature_count": len(features),
    }


def _download_geology_knowledge() -> dict[str, Any]:
    """Cache the real public ore-control reference used by the report.

    This is kept as a raw source file so the Stage 5 ingestion pipeline can
    persist the parser output and citations.  The report is not allowed to
    copy the web abstract directly into its answer.
    """
    path = RAW / "knowledge" / "zhaoping_fault_gold_mineralization_2025.pdf"
    _download(GEOLOGY_KNOWLEDGE_URL, path, timeout=300)
    return {
        "source_url": GEOLOGY_KNOWLEDGE_URL,
        "path": str(path.relative_to(ROOT)),
        "bytes": path.stat().st_size,
        "sha256": _sha256(path),
    }


def _write_float_raster(path: Path, array: np.ndarray, profile: dict[str, Any], *, nodata: float = -9999.0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    output_profile = dict(profile)
    output_profile.update(dtype="float32", count=1, nodata=nodata, compress="lzw", tiled=False)
    if path.exists():
        path.unlink()
    with rasterio.open(path, "w", **output_profile) as dataset:
        dataset.write(np.where(np.isfinite(array), array, nodata).astype("float32"), 1)


def _prepare_dem(boundary: dict[str, Any]) -> dict[str, Any]:
    raw_hgt = RAW / "dem" / "N37E120.hgt.gz"
    _download(SRTM_URL, raw_hgt)
    with gzip.open(raw_hgt, "rb") as stream:
        values = np.frombuffer(stream.read(), dtype=">i2").reshape((3601, 3601))
    source_path = RAW / "dem" / "N37E120.hgt.tif"
    profile = {
        "driver": "GTiff",
        "height": values.shape[0],
        "width": values.shape[1],
        "count": 1,
        "dtype": "int16",
        "crs": CRS.from_epsg(4326),
        "transform": from_origin(120.0, 38.0, 1 / 3600, 1 / 3600),
        "nodata": -32768,
    }
    if not source_path.exists():
        source_path.parent.mkdir(parents=True, exist_ok=True)
        with rasterio.open(source_path, "w", **profile) as dataset:
            dataset.write(values, 1)
    with rasterio.open(source_path) as source:
        cropped, transform = raster_mask(source, [boundary["geometry"]], crop=True, nodata=-32768)
        crop_profile = source.profile.copy()
        crop_profile.update(
            height=cropped.shape[1],
            width=cropped.shape[2],
            transform=transform,
            compress="lzw",
            tiled=False,
        )
    elevation_wgs84 = PROCESSED / "dem" / "zhaoyuan_elevation_wgs84.tif"
    elevation_wgs84.parent.mkdir(parents=True, exist_ok=True)
    if elevation_wgs84.exists():
        elevation_wgs84.unlink()
    with rasterio.open(elevation_wgs84, "w", **crop_profile) as dataset:
        dataset.write(cropped)
    projected_path = PROCESSED / "dem" / "zhaoyuan_elevation_utm51.tif"
    if projected_path.exists():
        projected_path.unlink()
    with rasterio.open(elevation_wgs84) as source:
        transform, width, height = calculate_default_transform(
            source.crs, "EPSG:32651", source.width, source.height, *source.bounds
        )
        projected_profile = source.profile.copy()
        projected_profile.update(
            crs="EPSG:32651",
            transform=transform,
            width=width,
            height=height,
            compress="lzw",
            tiled=False,
        )
        with rasterio.open(projected_path, "w", **projected_profile) as destination:
            reproject(
                source=rasterio.band(source, 1),
                destination=rasterio.band(destination, 1),
                src_transform=source.transform,
                src_crs=source.crs,
                dst_transform=transform,
                dst_crs="EPSG:32651",
                resampling=Resampling.bilinear,
                src_nodata=-32768,
                dst_nodata=-32768,
            )
    with rasterio.open(projected_path) as source:
        dem = source.read(1).astype("float32")
        nodata = source.nodata if source.nodata is not None else -32768
        valid = dem != nodata
        values_float = np.where(valid, dem, np.nan)
        pixel_y = abs(source.transform.e)
        pixel_x = abs(source.transform.a)
        gradient_y, gradient_x = np.gradient(values_float, pixel_y, pixel_x)
        slope = np.degrees(np.arctan(np.sqrt(gradient_x**2 + gradient_y**2)))
        aspect = (np.degrees(np.arctan2(-gradient_x, gradient_y)) + 360.0) % 360.0
        relief = maximum_filter(np.where(valid, dem, np.nan_to_num(dem, nan=0.0)), size=11) - minimum_filter(
            np.where(valid, dem, np.nan_to_num(dem, nan=0.0)), size=11
        )
        raster_profile = source.profile.copy()
    _write_float_raster(PROCESSED / "dem" / "zhaoyuan_slope.tif", np.where(valid, slope, np.nan), raster_profile)
    _write_float_raster(PROCESSED / "dem" / "zhaoyuan_aspect.tif", np.where(valid, aspect, np.nan), raster_profile)
    _write_float_raster(PROCESSED / "dem" / "zhaoyuan_relief_11cell.tif", np.where(valid, relief, np.nan), raster_profile)
    return {
        "source_url": SRTM_URL,
        "raw_hgt": str(raw_hgt.relative_to(ROOT)),
        "source_tile": str(source_path.relative_to(ROOT)),
        "elevation_wgs84": str(elevation_wgs84.relative_to(ROOT)),
        "elevation_utm51": str(projected_path.relative_to(ROOT)),
        "derived": [
            str((PROCESSED / "dem" / "zhaoyuan_slope.tif").relative_to(ROOT)),
            str((PROCESSED / "dem" / "zhaoyuan_aspect.tif").relative_to(ROOT)),
            str((PROCESSED / "dem" / "zhaoyuan_relief_11cell.tif").relative_to(ROOT)),
        ],
    }


def _path_metadata(path: Path) -> dict[str, Any]:
    result: dict[str, Any] = {"path": str(path.relative_to(ROOT)), "bytes": path.stat().st_size, "sha256": _sha256(path)}
    if path.suffix.lower() in {".geojson", ".json"}:
        document = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(document, dict) and document.get("type") == "FeatureCollection":
            result["feature_count"] = len(document.get("features", []))
    if path.suffix.lower() in {".tif"}:
        with rasterio.open(path) as dataset:
            result["raster"] = {
                "crs": str(dataset.crs),
                "width": dataset.width,
                "height": dataset.height,
                "dtype": dataset.dtypes[0],
                "nodata": dataset.nodata,
                "bounds": [dataset.bounds.left, dataset.bounds.bottom, dataset.bounds.right, dataset.bounds.top],
            }
    return result


def prepare() -> dict[str, Any]:
    for directory in (RAW, PROCESSED, METADATA):
        directory.mkdir(parents=True, exist_ok=True)
    boundary_result, boundary = _download_boundary()
    mrds, gold, regional_gold_count = _download_mrds(boundary["geometry"])
    roads, waterways = _download_osm()
    faults = _download_active_faults(boundary)
    geology_knowledge = _download_geology_knowledge()
    dem = _prepare_dem(boundary)
    files = [
        RAW / "mrds" / "mrds_jiaodong_bbox.geojson",
        PROCESSED / "deposits" / "zhaoyuan_gold_deposits.geojson",
        PROCESSED / "deposits" / "zhaoyuan_gold_deposits.csv",
        RAW / "context" / "zhaoyuan_nominatim.json",
        PROCESSED / "context" / "zhaoyuan_boundary.geojson",
        PROCESSED / "context" / "zhaoyuan_major_roads.geojson",
        PROCESSED / "context" / "zhaoyuan_waterways.geojson",
        RAW / "faults" / "shandong_active_faults.json",
        PROCESSED / "context" / "zhaoyuan_active_faults.geojson",
        RAW / "knowledge" / "zhaoping_fault_gold_mineralization_2025.pdf",
        RAW / "dem" / "N37E120.hgt.gz",
        RAW / "dem" / "N37E120.hgt.tif",
        PROCESSED / "dem" / "zhaoyuan_elevation_wgs84.tif",
        PROCESSED / "dem" / "zhaoyuan_elevation_utm51.tif",
        PROCESSED / "dem" / "zhaoyuan_slope.tif",
        PROCESSED / "dem" / "zhaoyuan_aspect.tif",
        PROCESSED / "dem" / "zhaoyuan_relief_11cell.tif",
    ]
    manifest = {
        "scenario_id": SCENARIO_ID,
        "project_name": "山东省招远市金矿找矿靶区评价",
        "generated_at": datetime.now(UTC).isoformat(),
        "sources": {
            "mrds": MRDS_URL,
            "nominatim": NOMINATIM_URL,
            "openstreetmap": "https://www.openstreetmap.org/copyright",
            "overpass": list(OVERPASS_ENDPOINTS),
            "srtm": SRTM_URL,
            "active_faults": ACTIVE_FAULT_URL,
            "ore_control_knowledge": GEOLOGY_KNOWLEDGE_URL,
        },
        "boundary": {
            "display_name": boundary_result.get("display_name"),
            "osm_type": boundary_result.get("osm_type"),
            "osm_id": boundary_result.get("osm_id"),
        },
        "counts": {
            "mrds_bbox": len(mrds.get("features", [])),
            "gold_deposits_regional": regional_gold_count,
            "gold_deposits": len(gold),
            "major_roads": len(roads.get("features", [])),
            "waterways": len(waterways.get("features", [])),
            "active_faults": faults["zhaoyuan_feature_count"],
            "active_faults_source_total": faults["regional_source_count"],
        },
        "active_faults": faults,
        "ore_control_knowledge": geology_knowledge,
        "dem": dem,
        "files": [_path_metadata(path) for path in files if path.exists()],
        "quality": {
            "synthetic_features": False,
            "gold_filter": "code_list contains AU or source name contains Gold/金, then boundary covers point",
            "derived_products": ["elevation", "slope", "aspect", "11-cell local relief"],
            "gold_grade_policy": "source grade is retained; no numeric grade is invented",
            "active_fault_policy": "public Shandong active-fault polylines clipped by the real Zhaoyuan boundary; no synthetic features",
            "ore_control_knowledge_policy": "public research paper ingested through the existing RAG parser and citation pipeline; not a site-specific reserve or grade estimate",
        },
    }
    _write_json(METADATA / "manifest.json", manifest)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="scenario root (reserved for compatibility)")
    parser.parse_args()
    result = prepare()
    print(json.dumps({"scenario_id": result["scenario_id"], "counts": result["counts"], "files": len(result["files"])}, ensure_ascii=False))
