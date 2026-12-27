from __future__ import annotations

import ast
import json
import operator
import re
from collections.abc import Callable
from datetime import date, datetime
from typing import Any

import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree
from shapely import affinity
from shapely.geometry import LineString, Point
from shapely.geometry.base import BaseGeometry
from shapely.ops import triangulate as shapely_triangulate
from shapely.ops import voronoi_diagram

from app.workflow.artifacts import ArtifactStore
from app.workflow.compiler import ExecutableNode
from app.workflow.runtime import ExecutionContext
from app.workflow.schemas import ArtifactRef, ToolExecutionResult


class GISExecutionError(ValueError):
    pass


class GeoDataCatalog:
    def __init__(self, layers: dict[str, gpd.GeoDataFrame] | None = None) -> None:
        self.layers = dict(layers or {})

    def get(self, key: str) -> gpd.GeoDataFrame:
        try:
            return self.layers[key]
        except KeyError as exc:
            raise GISExecutionError(f"vector input is not available: {key}") from exc

    def put(self, key: str, frame: gpd.GeoDataFrame) -> None:
        self.layers[key] = frame


class GeoPandasToolAdapter:
    def __init__(self, artifact_store: ArtifactStore | None = None) -> None:
        self.artifact_store = artifact_store or ArtifactStore()

    def run(
        self,
        node: ExecutableNode,
        inputs: dict[str, Any],
        params: dict[str, Any],
        context: ExecutionContext,
    ) -> ToolExecutionResult:
        frame = getattr(self, node.node.tool_name.split(".", 1)[1])(inputs, params, context)
        if isinstance(frame, ToolExecutionResult):
            return frame
        return self._store_frame(frame, node, context)

    def buffer(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        frame = _frame(inputs, "input", context)
        distance = float(params["distance"])
        unit = params.get("distance_unit", "m")
        if unit in {"km", "kilometer", "kilometre"}:
            distance *= 1000
        if (
            unit in {"m", "km", "meter", "metre", "kilometer", "kilometre"}
            and frame.crs
            and frame.crs.is_geographic
        ):
            raise GISExecutionError("metric buffer requires projected CRS; add vector.reproject")
        result = frame.copy()
        # Preserve the active geometry column name.  Assigning a new
        # ``geometry`` column while the source is named ``geom`` leaves two
        # geometry columns; GeoPandas then tries to JSON-encode the inactive
        # Polygon column as a normal attribute.
        result[frame.geometry.name] = frame.geometry.buffer(
            distance, resolution=int(params.get("segments", 8))
        )
        if params.get("dissolve"):
            result = gpd.GeoDataFrame(geometry=[result.geometry.unary_union], crs=frame.crs)
        return result

    def clip(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        frame, mask = _frame(inputs, "input", context), _frame(inputs, "mask", context)
        _same_crs(frame, mask)
        return gpd.clip(frame, mask)

    def intersection(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        left, right = _frame(inputs, "left", context), _frame(inputs, "right", context)
        _same_crs(left, right)
        return gpd.overlay(left, right, how="intersection", keep_geom_type=False)

    def union(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        left, right = _frame(inputs, "left", context), _frame(inputs, "right", context)
        _same_crs(left, right)
        return gpd.overlay(left, right, how="union", keep_geom_type=False)

    def difference(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        left, right = _frame(inputs, "left", context), _frame(inputs, "right", context)
        _same_crs(left, right)
        return gpd.overlay(left, right, how="difference", keep_geom_type=False)

    def dissolve(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        frame = _frame(inputs, "input", context)
        field = params.get("by_field")
        if field and field not in frame.columns:
            raise GISExecutionError(f"field not found: {field}")
        return (
            frame.dissolve(by=field, as_index=False)
            if field
            else gpd.GeoDataFrame(geometry=[frame.geometry.unary_union], crs=frame.crs)
        )

    def reproject(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        frame = _frame(inputs, "input", context)
        target = params.get("target_crs")
        if not target:
            raise GISExecutionError("target_crs is required")
        return frame.to_crs(target)

    def select_by_attribute(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        frame = _frame(inputs, "input", context)
        mask = _safe_filter(frame, str(params.get("expression", "")))
        return frame.loc[mask].copy()

    def select_by_location(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        frame, mask = _frame(inputs, "input", context), _frame(inputs, "mask", context)
        _same_crs(frame, mask)
        predicate = params.get("predicate", "intersects")
        return frame.loc[
            frame.geometry.apply(
                lambda geom: any(getattr(geom, predicate)(item) for item in mask.geometry)
            )
        ].copy()

    def spatial_join(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        left, right = _frame(inputs, "left", context), _frame(inputs, "right", context)
        _same_crs(left, right)
        predicate = params.get("predicate", "intersects")
        if predicate not in {"intersects", "within", "contains", "touches", "crosses"}:
            raise GISExecutionError("unsupported spatial predicate")
        rows: list[dict[str, Any]] = []
        for _, left_row in left.iterrows():
            matches = [
                right_row
                for _, right_row in right.iterrows()
                if getattr(left_row.geometry, predicate)(right_row.geometry)
            ]
            for right_row in matches:
                row = left_row.to_dict()
                row.update(
                    {
                        f"right_{key}": value
                        for key, value in right_row.to_dict().items()
                        if key != "geometry"
                    }
                )
                rows.append(row)
        return gpd.GeoDataFrame(rows, geometry="geometry", crs=left.crs)

    def nearest(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        left, right = _frame(inputs, "left", context), _frame(inputs, "right", context)
        _same_crs(left, right)
        rows: list[dict[str, Any]] = []
        for _, left_row in left.iterrows():
            nearest = min(
                right.itertuples(), key=lambda row: left_row.geometry.distance(row.geometry)
            )
            row = left_row.to_dict()
            row["nearest_distance"] = left_row.geometry.distance(nearest.geometry)
            rows.append(row)
        return gpd.GeoDataFrame(rows, geometry="geometry", crs=left.crs)

    def fix_geometries(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        frame = _frame(inputs, "input", context).copy()
        frame[frame.geometry.name] = frame.geometry.apply(_make_valid)
        return frame

    def multipart_to_singlepart(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        return _frame(inputs, "input", context).explode(index_parts=False, ignore_index=True)

    def centroids(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        frame = _frame(inputs, "input", context).copy()
        frame[frame.geometry.name] = frame.geometry.centroid
        return frame

    def convex_hull(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        frame = _frame(inputs, "input", context)
        if frame.empty:
            raise GISExecutionError("convex_hull requires at least one feature")
        union = (
            frame.geometry.union_all()
            if hasattr(frame.geometry, "union_all")
            else frame.geometry.unary_union
        )
        geometry = union.convex_hull
        return gpd.GeoDataFrame({"geometry": [geometry]}, geometry="geometry", crs=frame.crs)

    def polygon_to_line(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        frame = _frame(inputs, "input", context).copy()
        if not frame.geometry.geom_type.isin(["Polygon", "MultiPolygon"]).all():
            raise GISExecutionError("polygon_to_line requires polygon geometries")
        frame[frame.geometry.name] = frame.geometry.boundary
        return frame

    def points_along_lines(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        frame = _frame(inputs, "input", context)
        if not frame.geometry.geom_type.isin(["LineString", "MultiLineString"]).all():
            raise GISExecutionError("points_along_lines requires line geometries")
        interval = float(params.get("interval", 0))
        if interval <= 0:
            raise GISExecutionError("points_along_lines interval must be greater than zero")
        if frame.crs and frame.crs.is_geographic:
            raise GISExecutionError("metric line sampling requires projected CRS")
        include_end = bool(params.get("include_end", True))
        rows: list[dict[str, Any]] = []
        geometry_column = frame.geometry.name
        for feature_index, row in frame.iterrows():
            geometry = row[geometry_column]
            length = float(geometry.length)
            distances = [index * interval for index in range(int(length // interval) + 1)]
            if include_end and (not distances or abs(distances[-1] - length) > 1e-9):
                distances.append(length)
            for sequence, distance in enumerate(distances):
                rows.append(
                    {
                        "source_index": str(feature_index),
                        "sequence": sequence,
                        "distance": distance,
                        "geometry": geometry.interpolate(distance),
                    }
                )
        return gpd.GeoDataFrame(rows, geometry="geometry", crs=frame.crs)

    def minimum_bounding_geometry(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        frame = _frame(inputs, "input", context)
        if frame.empty:
            raise GISExecutionError("minimum_bounding_geometry requires features")
        geometry_type = str(params.get("geometry_type", "oriented_rectangle"))
        per_feature = bool(params.get("per_feature", False))

        def bounding(geometry: BaseGeometry) -> BaseGeometry:
            if geometry_type == "envelope":
                return geometry.envelope
            if geometry_type == "convex_hull":
                return geometry.convex_hull
            if geometry_type == "oriented_rectangle":
                return geometry.minimum_rotated_rectangle
            raise GISExecutionError("unsupported minimum bounding geometry type")

        if per_feature:
            result = frame.copy()
            result[frame.geometry.name] = frame.geometry.map(bounding)
            return result
        union = (
            frame.geometry.union_all()
            if hasattr(frame.geometry, "union_all")
            else frame.geometry.unary_union
        )
        return gpd.GeoDataFrame({"geometry": [bounding(union)]}, geometry="geometry", crs=frame.crs)

    def voronoi(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        frame = _frame(inputs, "input", context)
        if frame.empty or not frame.geometry.geom_type.eq("Point").all():
            raise GISExecutionError("voronoi requires point geometries")
        union = (
            frame.geometry.union_all()
            if hasattr(frame.geometry, "union_all")
            else frame.geometry.unary_union
        )
        if len({point.wkb for point in frame.geometry}) < 2:
            raise GISExecutionError("voronoi requires at least two unique points")
        tolerance = float(params.get("tolerance", 0))
        if tolerance < 0:
            raise GISExecutionError("voronoi tolerance cannot be negative")
        diagram = voronoi_diagram(union, tolerance=tolerance, edges=False)
        return gpd.GeoDataFrame(
            {"geometry": list(diagram.geoms)}, geometry="geometry", crs=frame.crs
        )

    def mean_center(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        frame = _projected_frame(inputs, "input", context, "mean_center")
        coordinates, weights = _centroid_coordinates(frame, params.get("weight_field"))
        center = np.average(coordinates, axis=0, weights=weights)
        return gpd.GeoDataFrame(
            {"geometry": [Point(float(center[0]), float(center[1]))]},
            geometry="geometry",
            crs=frame.crs,
        )

    def central_feature(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        frame = _projected_frame(inputs, "input", context, "central_feature")
        coordinates, weights = _centroid_coordinates(frame, params.get("weight_field"))
        center = np.average(coordinates, axis=0, weights=weights)
        distances = np.linalg.norm(coordinates - center, axis=1)
        return frame.iloc[[int(np.argmin(distances))]].copy()

    def standard_deviation_ellipse(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        frame = _projected_frame(inputs, "input", context, "standard_deviation_ellipse")
        coordinates, weights = _centroid_coordinates(frame, params.get("weight_field"))
        if len(coordinates) < 2:
            raise GISExecutionError("standard_deviation_ellipse requires at least two features")
        center = np.average(coordinates, axis=0, weights=weights)
        centered = coordinates - center
        covariance = np.cov(centered.T, aweights=weights, ddof=0)
        eigenvalues, eigenvectors = np.linalg.eigh(covariance)
        order = np.argsort(eigenvalues)[::-1]
        eigenvalues, eigenvectors = eigenvalues[order], eigenvectors[:, order]
        deviations = float(params.get("standard_deviations", 1))
        if not 0 < deviations <= 3:
            raise GISExecutionError("standard_deviations must be greater than 0 and at most 3")
        axes = np.sqrt(np.maximum(eigenvalues, 0)) * deviations
        if axes[0] <= 0:
            raise GISExecutionError("features do not define a two-dimensional distribution")
        axes[1] = max(float(axes[1]), float(axes[0]) * 1e-9)
        angle = float(np.degrees(np.arctan2(eigenvectors[1, 0], eigenvectors[0, 0])))
        geometry = Point(float(center[0]), float(center[1])).buffer(1, resolution=64)
        geometry = affinity.scale(geometry, xfact=float(axes[0]), yfact=float(axes[1]))
        geometry = affinity.rotate(geometry, angle, origin=(float(center[0]), float(center[1])))
        return gpd.GeoDataFrame(
            {
                "center_x": [float(center[0])],
                "center_y": [float(center[1])],
                "major_axis": [float(axes[0])],
                "minor_axis": [float(axes[1])],
                "rotation": [angle],
                "geometry": [geometry],
            },
            geometry="geometry",
            crs=frame.crs,
        )

    def nearest_neighbor_index(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> ToolExecutionResult:
        frame = _projected_frame(inputs, "input", context, "nearest_neighbor_index")
        coordinates, _weights = _centroid_coordinates(frame, None)
        if len(coordinates) < 2:
            raise GISExecutionError("nearest_neighbor_index requires at least two features")
        distances, _indices = cKDTree(coordinates).query(coordinates, k=2)
        observed = float(np.mean(distances[:, 1]))
        hull_area = float(frame.geometry.union_all().convex_hull.area)
        if hull_area <= 0:
            raise GISExecutionError("nearest_neighbor_index requires a non-zero study area")
        expected = 0.5 / np.sqrt(len(coordinates) / hull_area)
        ratio = observed / expected
        payload = {
            "feature_count": len(coordinates),
            "observed_mean_distance": observed,
            "expected_mean_distance": float(expected),
            "nearest_neighbor_ratio": float(ratio),
        }
        stored = self.artifact_store.put_bytes(
            json.dumps(payload, ensure_ascii=False).encode(),
            project_id=context.project_id,
            workflow_run_id=context.run_id,
            node_run_id="nearest_neighbor_index",
            artifact_type="table",
            file_format="json",
            provenance={"tool_name": "vector.nearest_neighbor_index"},
        )
        return ToolExecutionResult(
            outputs={"output": stored.ref}, metrics=payload, provenance=stored.provenance
        )

    def moran_i(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> ToolExecutionResult:
        """Compute global Moran's I from a deterministic k-nearest-neighbour graph."""

        frame = _projected_frame(inputs, "input", context, "moran_i")
        field = str(params.get("value_field", ""))
        values = _numeric_values(frame, field, "moran_i")
        coordinates, _weights = _centroid_coordinates(frame, None)
        count = len(values)
        if count < 3:
            raise GISExecutionError("moran_i requires at least three features")
        neighbour_count = int(params.get("neighbors", 8))
        neighbour_count = min(max(1, neighbour_count), count - 1)
        _distances, indices = cKDTree(coordinates).query(coordinates, k=neighbour_count + 1)
        centered = values - values.mean()
        denominator = float(np.dot(centered, centered))
        if denominator <= 0:
            raise GISExecutionError("moran_i requires a non-constant value field")
        numerator = 0.0
        for row_index, neighbors in enumerate(indices):
            for neighbor_index in neighbors[1:]:
                numerator += float(centered[row_index] * centered[int(neighbor_index)])
        weight_sum = float(count * neighbour_count)
        statistic = float((count / weight_sum) * (numerator / denominator))
        expected = -1.0 / (count - 1)
        payload = {
            "feature_count": count,
            "value_field": field,
            "neighbors": neighbour_count,
            "moran_i": statistic,
            "expected_i": expected,
            "interpretation": "positive_spatial_autocorrelation"
            if statistic > expected
            else "negative_or_random_spatial_autocorrelation",
        }
        stored = self.artifact_store.put_bytes(
            json.dumps(payload, ensure_ascii=False).encode(),
            project_id=context.project_id,
            workflow_run_id=context.run_id,
            node_run_id="moran_i",
            artifact_type="table",
            file_format="json",
            provenance={"tool_name": "vector.moran_i", "weight_model": "knn_binary"},
        )
        return ToolExecutionResult(
            outputs={"output": stored.ref}, metrics=payload, provenance=stored.provenance
        )

    def hotspot_gi_star(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        """Attach deterministic Getis-Ord Gi* z scores using binary kNN weights."""

        frame = _projected_frame(inputs, "input", context, "hotspot_gi_star").copy()
        field = str(params.get("value_field", ""))
        values = _numeric_values(frame, field, "hotspot_gi_star")
        count = len(values)
        if count < 3:
            raise GISExecutionError("hotspot_gi_star requires at least three features")
        neighbour_count = min(max(1, int(params.get("neighbors", 8))), count - 1)
        coordinates, _weights = _centroid_coordinates(frame, None)
        _distances, indices = cKDTree(coordinates).query(coordinates, k=neighbour_count + 1)
        mean = float(values.mean())
        std = float(values.std(ddof=1))
        if std <= 0:
            raise GISExecutionError("hotspot_gi_star requires a non-constant value field")
        critical_z = float(params.get("critical_z", 1.96))
        if critical_z <= 0:
            raise GISExecutionError("critical_z must be greater than zero")
        scores: list[float] = []
        labels: list[str] = []
        for neighbors in indices:
            # The returned kNN index includes the focal observation, as Gi* does.
            local_values = values[np.asarray(neighbors, dtype=int)]
            weight_sum = float(len(neighbors))
            denominator = std * np.sqrt(
                max(0.0, (count * weight_sum - weight_sum**2) / (count - 1))
            )
            score = float((float(local_values.sum()) - mean * weight_sum) / denominator)
            scores.append(score)
            labels.append(
                "hot_spot"
                if score >= critical_z
                else "cold_spot"
                if score <= -critical_z
                else "not_significant"
            )
        frame["gi_star_z"] = scores
        frame["gi_star_class"] = labels
        return frame

    def local_moran_i(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        """Attach a deterministic Local Moran/LISA cluster classification.

        The workflow runtime deliberately uses the same binary kNN graph as the
        global Moran and Gi* tools.  The result is an auditable exploratory
        statistic (local I, standardized value and spatial lag); it is not a
        replacement for a study-specific permutation test.
        """

        frame = _projected_frame(inputs, "input", context, "local_moran_i").copy()
        field = str(params.get("value_field", ""))
        values = _numeric_values(frame, field, "local_moran_i")
        count = len(values)
        if count < 3:
            raise GISExecutionError("local_moran_i requires at least three features")
        neighbour_count = min(max(1, int(params.get("neighbors", 8))), count - 1)
        critical_z = float(params.get("critical_z", 1.96))
        if critical_z <= 0:
            raise GISExecutionError("critical_z must be greater than zero")
        coordinates, _weights = _centroid_coordinates(frame, None)
        _distances, indices = cKDTree(coordinates).query(coordinates, k=neighbour_count + 1)
        centered = values - values.mean()
        variance = float(np.mean(centered**2))
        if variance <= 0:
            raise GISExecutionError("local_moran_i requires a non-constant value field")
        standardized = centered / np.sqrt(variance)
        spatial_lag = np.asarray(
            [
                float(np.mean(standardized[np.asarray(neighbors[1:], dtype=int)]))
                for neighbors in indices
            ]
        )
        local_i = standardized * spatial_lag
        # A bounded, deterministic screening score.  The UI should label this
        # as exploratory significance until a permutation test is requested.
        lag_scale = float(np.std(spatial_lag, ddof=1)) if count > 1 else 0.0
        z_score = local_i / max(lag_scale, 1e-12)
        clusters: list[str] = []
        for value_z, lag_z, local_z in zip(standardized, spatial_lag, z_score, strict=True):
            if abs(float(local_z)) < critical_z:
                clusters.append("not_significant")
            elif value_z >= 0 and lag_z >= 0:
                clusters.append("high_high")
            elif value_z < 0 and lag_z < 0:
                clusters.append("low_low")
            elif value_z >= 0:
                clusters.append("high_low")
            else:
                clusters.append("low_high")
        frame["standardized_value"] = standardized
        frame["spatial_lag"] = spatial_lag
        frame["local_moran_i"] = local_i
        frame["lisa_z"] = z_score
        frame["lisa_cluster"] = clusters
        return frame

    def weighted_site_score(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        """Rank candidates with explicit, auditable min-max weighted scoring."""

        frame = _frame(inputs, "candidates", context).copy()
        if frame.empty:
            raise GISExecutionError("weighted_site_score requires candidate features")
        raw_weights = params.get("weights")
        if not isinstance(raw_weights, dict) or not raw_weights:
            raise GISExecutionError("weighted_site_score weights must be a non-empty object")
        weights = {str(field): float(weight) for field, weight in raw_weights.items()}
        if any(weight < 0 for weight in weights.values()) or sum(weights.values()) <= 0:
            raise GISExecutionError(
                "weighted_site_score weights must be non-negative with a positive sum"
            )
        direction = params.get("higher_is_better", {})
        if direction is not None and not isinstance(direction, dict):
            raise GISExecutionError("higher_is_better must be an object when provided")
        score = np.zeros(len(frame), dtype=float)
        total_weight = sum(weights.values())
        for field, raw_weight in weights.items():
            values = _numeric_values(frame, field, "weighted_site_score")
            minimum, maximum = float(values.min()), float(values.max())
            normalized = (
                np.ones(len(values))
                if maximum == minimum
                else (values - minimum) / (maximum - minimum)
            )
            if isinstance(direction, dict) and direction.get(field) is False:
                normalized = 1 - normalized
            score += normalized * (raw_weight / total_weight)
        frame["site_score"] = score
        frame["site_rank"] = pd.Series(score, index=frame.index).rank(
            method="dense", ascending=False
        ).astype(int)
        return frame

    def network_shortest_path(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        """Find the shortest path after snapping endpoints to a line network."""
        network, origins, destinations = _network_inputs(inputs, context, require_destination=True)
        assert destinations is not None
        graph = _line_graph(network)
        start = _nearest_graph_node(graph, origins.geometry.iloc[0])
        end = _nearest_graph_node(graph, destinations.geometry.iloc[0])
        tolerance = params.get("snap_tolerance")
        if tolerance not in (None, ""):
            tolerance = float(tolerance)
            if tolerance <= 0:
                raise GISExecutionError("snap_tolerance must be greater than zero")
            if Point(start).distance(origins.geometry.iloc[0]) > tolerance:
                raise GISExecutionError("origin is outside snap_tolerance")
            if Point(end).distance(destinations.geometry.iloc[0]) > tolerance:
                raise GISExecutionError("destination is outside snap_tolerance")
        try:
            path = nx.shortest_path(graph, start, end, weight="weight")
            cost = nx.shortest_path_length(graph, start, end, weight="weight")
        except (nx.NetworkXNoPath, nx.NodeNotFound) as exc:
            raise GISExecutionError("no connected path exists between the endpoints") from exc
        return gpd.GeoDataFrame(
            {"total_cost": [float(cost)]}, geometry=[LineString(path)], crs=network.crs
        )

    def network_service_area(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        """Return complete network segments reachable within a maximum path distance."""
        network, origins, _destinations = _network_inputs(inputs, context)
        graph = _line_graph(network)
        max_distance = float(params.get("max_distance", 0))
        if max_distance <= 0:
            raise GISExecutionError("max_distance must be greater than zero")
        start_nodes = {_nearest_graph_node(graph, point) for point in origins.geometry}
        distances = nx.multi_source_dijkstra_path_length(
            graph, start_nodes, cutoff=max_distance, weight="weight"
        )
        records = [
            {
                "travel_cost": float(max(distances[first], distances[second])),
                "geometry": edge["geometry"],
            }
            for first, second, edge in graph.edges(data=True)
            if first in distances and second in distances
        ]
        if not records:
            raise GISExecutionError("service area contains no reachable network segments")
        return gpd.GeoDataFrame(records, geometry="geometry", crs=network.crs)

    def simplify(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        frame = _frame(inputs, "input", context).copy()
        tolerance = float(params.get("tolerance", 0))
        if tolerance <= 0:
            raise GISExecutionError("simplify tolerance must be greater than zero")
        frame[frame.geometry.name] = frame.geometry.simplify(
            tolerance, preserve_topology=bool(params.get("preserve_topology", True))
        )
        return frame

    def merge(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        left = _frame(inputs, "input_1", context)
        right = _frame(inputs, "input_2", context)
        _same_crs(left, right)
        if list(left.columns) != list(right.columns):
            raise GISExecutionError("vector.merge inputs must have identical fields")
        return gpd.GeoDataFrame(
            pd.concat([left, right], ignore_index=True), geometry=left.geometry.name, crs=left.crs
        )

    def triangulate(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        frame = _frame(inputs, "input", context)
        if frame.empty:
            raise GISExecutionError("triangulate requires at least one feature")
        union = (
            frame.geometry.union_all()
            if hasattr(frame.geometry, "union_all")
            else frame.geometry.unary_union
        )
        triangles = shapely_triangulate(union)
        if not triangles:
            raise GISExecutionError("triangulate produced no triangles")
        return gpd.GeoDataFrame({"geometry": triangles}, geometry="geometry", crs=frame.crs)

    def calculate_field(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> gpd.GeoDataFrame:
        frame = _frame(inputs, "input", context).copy()
        field, expression = str(params.get("field", "")), str(params.get("expression", ""))
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", field):
            raise GISExecutionError("invalid field name")
        frame[field] = _safe_calculate(frame, expression)
        return frame

    def statistics(
        self, inputs: dict[str, Any], params: dict[str, Any], context: ExecutionContext
    ) -> ToolExecutionResult:
        frame = _frame(inputs, "input", context)
        field = params.get("field")
        if field and field not in frame.columns:
            raise GISExecutionError(f"field not found: {field}")
        series = frame[field] if field else pd.Series([len(frame)])
        payload = {
            "count": int(series.count()),
            "min": _number(series.min()),
            "max": _number(series.max()),
            "mean": _number(series.mean()),
        }
        raw = json.dumps(payload, ensure_ascii=False).encode()
        artifact = self.artifact_store.put_bytes(
            raw,
            project_id=context.project_id,
            workflow_run_id=context.run_id,
            node_run_id=node.node.id if (node := getattr(context, "node", None)) else "statistics",
            artifact_type="table",
            file_format="json",
            provenance={"tool_name": "vector.statistics"},
        )
        return ToolExecutionResult(
            outputs={"output": artifact.ref},
            metrics=payload,
            provenance={"tool_name": "vector.statistics"},
        )

    def _store_frame(
        self, frame: gpd.GeoDataFrame, node: ExecutableNode, context: ExecutionContext
    ) -> ToolExecutionResult:
        if not isinstance(frame, gpd.GeoDataFrame):
            raise GISExecutionError("vector handler did not return GeoDataFrame")
        serializable = frame.copy()
        geometry_column = serializable.geometry.name
        for column in list(serializable.columns):
            if column == geometry_column:
                continue
            if isinstance(serializable[column].dtype, gpd.array.GeometryDtype):
                serializable = serializable.drop(columns=[column])
                continue
            serializable[column] = serializable[column].map(
                lambda value: value.isoformat() if isinstance(value, (date, datetime)) else value
            )
        content = serializable.to_json().encode()
        geometry_type = str(frame.geometry.geom_type.mode().iloc[0]) if not frame.empty else None
        bbox = frame.total_bounds.tolist() if not frame.empty else None
        store = context.artifact_store or self.artifact_store
        artifact = store.put_bytes(
            content,
            project_id=context.project_id,
            workflow_run_id=context.run_id,
            node_run_id=node.node.id,
            artifact_type="vector",
            file_format="geojson",
            metadata={"feature_count": len(frame)},
            provenance={
                "workflow_id": context.workflow_id,
                "tool_name": node.node.tool_name,
                "tool_version": node.node.tool_version,
                "project_id": context.project_id,
            },
        )
        if context.data_catalog is not None and hasattr(context.data_catalog, "put"):
            context.data_catalog.put(artifact.ref.id, frame)
        artifact.ref.geometry_type = geometry_type
        artifact.ref.crs = frame.crs.to_string() if frame.crs else None
        artifact.ref.bbox = bbox
        return ToolExecutionResult(
            outputs={"output": artifact.ref},
            metrics={"feature_count": len(frame), "bbox": bbox},
            provenance=artifact.provenance,
        )


def _frame(inputs: dict[str, Any], key: str, context: ExecutionContext) -> gpd.GeoDataFrame:
    value = inputs.get(key)
    if isinstance(value, gpd.GeoDataFrame):
        return value
    if isinstance(value, ArtifactRef) and context.data_catalog is not None:
        return context.data_catalog.get(value.id)
    if hasattr(value, "ref") and context.data_catalog is not None:
        value = value.ref.id
    if isinstance(value, str) and context.data_catalog is not None:
        return context.data_catalog.get(value)
    raise GISExecutionError(f"vector input is not available: {key}")


def _same_crs(left: gpd.GeoDataFrame, right: gpd.GeoDataFrame) -> None:
    if not left.crs or not right.crs or left.crs != right.crs:
        raise GISExecutionError("vector inputs must have identical CRS; add vector.reproject")


def _projected_frame(
    inputs: dict[str, Any], key: str, context: ExecutionContext, operation: str
) -> gpd.GeoDataFrame:
    frame = _frame(inputs, key, context)
    if frame.empty:
        raise GISExecutionError(f"{operation} requires at least one feature")
    if frame.crs is None or frame.crs.is_geographic:
        raise GISExecutionError(f"{operation} requires a projected CRS")
    return frame


def _numeric_values(frame: gpd.GeoDataFrame, field: str, operation: str) -> np.ndarray:
    if not field or field not in frame.columns:
        raise GISExecutionError(f"{operation} value_field does not exist: {field}")
    values = pd.to_numeric(frame[field], errors="coerce").to_numpy(dtype=float)
    if not np.isfinite(values).all():
        raise GISExecutionError(f"{operation} value_field must contain finite numeric values")
    return values


def _centroid_coordinates(
    frame: gpd.GeoDataFrame, weight_field: Any
) -> tuple[np.ndarray, np.ndarray | None]:
    centroids = frame.geometry.centroid
    coordinates = np.column_stack((centroids.x.to_numpy(), centroids.y.to_numpy()))
    if not weight_field:
        return coordinates, None
    field = str(weight_field)
    if field not in frame.columns:
        raise GISExecutionError(f"weight field not found: {field}")
    weights = pd.to_numeric(frame[field], errors="coerce").to_numpy(dtype=float)
    if not np.isfinite(weights).all() or (weights < 0).any() or weights.sum() <= 0:
        raise GISExecutionError("weights must be finite, non-negative and have a positive sum")
    return coordinates, weights


def _network_inputs(
    inputs: dict[str, Any],
    context: ExecutionContext,
    *,
    require_destination: bool = False,
) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame, gpd.GeoDataFrame | None]:
    network = _projected_frame(inputs, "network", context, "network analysis")
    origins = _projected_frame(inputs, "origins", context, "network analysis")
    destinations = (
        _projected_frame(inputs, "destinations", context, "network analysis")
        if require_destination
        else None
    )
    if not network.geometry.geom_type.isin(["LineString", "MultiLineString"]).all():
        raise GISExecutionError("network analysis requires line geometries")
    if not origins.geometry.geom_type.eq("Point").all():
        raise GISExecutionError("network origins must be points")
    _same_crs(network, origins)
    if destinations is not None:
        if not destinations.geometry.geom_type.eq("Point").all():
            raise GISExecutionError("network destinations must be points")
        _same_crs(network, destinations)
    return network, origins, destinations


def _line_graph(frame: gpd.GeoDataFrame) -> nx.Graph:
    graph = nx.Graph()
    for geometry in frame.geometry:
        lines = geometry.geoms if geometry.geom_type == "MultiLineString" else [geometry]
        for line in lines:
            coordinates = list(line.coords)
            for first, second in zip(coordinates, coordinates[1:], strict=False):
                segment = LineString([first, second])
                weight = float(segment.length)
                existing = graph.get_edge_data(tuple(first), tuple(second))
                if existing is None or weight < float(existing["weight"]):
                    graph.add_edge(
                        tuple(first), tuple(second), weight=weight, geometry=segment
                    )
    if graph.number_of_edges() == 0:
        raise GISExecutionError("line network contains no usable segments")
    return graph


def _nearest_graph_node(graph: nx.Graph, point: BaseGeometry) -> tuple[float, float]:
    return min(graph.nodes, key=lambda node: point.distance(Point(node)))


def _make_valid(value: BaseGeometry) -> BaseGeometry:
    if value.is_valid:
        return value
    try:
        from shapely import make_valid

        return make_valid(value)
    except ImportError:
        return value.buffer(0)


_OPERATORS: dict[str, Callable[[Any, Any], Any]] = {
    ">": operator.gt,
    ">=": operator.ge,
    "<": operator.lt,
    "<=": operator.le,
    "==": operator.eq,
    "!=": operator.ne,
}


def _safe_filter(frame: gpd.GeoDataFrame, expression: str) -> pd.Series:
    expression = expression.strip()
    if not expression or "eval" in expression.lower() or "__" in expression or ";" in expression:
        raise GISExecutionError("unsafe or empty attribute expression")
    terms = re.split(r"\s+(?:and|AND)\s+", expression)
    mask = pd.Series(True, index=frame.index)
    for term in terms:
        match = re.fullmatch(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*(>=|<=|==|!=|>|<)\s*(.+?)\s*", term)
        if not match or match.group(1) not in frame.columns:
            raise GISExecutionError("attribute expression is not allowlisted")
        raw = match.group(3).strip()
        try:
            value: Any = ast.literal_eval(raw)
        except (ValueError, SyntaxError):
            raise GISExecutionError("attribute literal is invalid") from None
        mask &= _OPERATORS[match.group(2)](frame[match.group(1)], value)
    return mask


def _safe_calculate(frame: gpd.GeoDataFrame, expression: str) -> Any:
    literal = expression.strip()
    try:
        return float(literal)
    except ValueError:
        pass
    match = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)\s*([+\-*/])\s*(-?\d+(?:\.\d+)?)", literal)
    if not match or match.group(1) not in frame.columns:
        raise GISExecutionError("field calculation expression is not allowlisted")
    number = float(match.group(3))
    operation = {"+": operator.add, "-": operator.sub, "*": operator.mul, "/": operator.truediv}[
        match.group(2)
    ]
    return operation(frame[match.group(1)], number)


def _number(value: Any) -> float | int | None:
    if pd.isna(value):
        return None
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value.item() if hasattr(value, "item") else value


def build_vector_handler(artifact_store: ArtifactStore | None = None) -> GeoPandasToolAdapter:
    return GeoPandasToolAdapter(artifact_store)
