from __future__ import annotations

import builtins
from collections.abc import Iterable

from app.workflow.schemas import GISToolDefinition, ToolPort


class UnknownGISToolError(KeyError):
    pass


def port_compatible(source: str, target: str) -> bool:
    if source == target or target in {"AnyVector", "AnyRaster", "Artifact"}:
        return True
    if source in {"Point", "LineString", "Polygon"} and target == "VectorLayer":
        return True
    if source in {"DEM", "ContinuousRaster", "CategoricalRaster"} and target == "RasterLayer":
        return True
    if source == "VectorLayer" and target == "AnyVector":
        return True
    if source == "RasterLayer" and target == "AnyRaster":
        return True
    # Generic raster adapters preserve the source grid/CRS but cannot encode
    # the semantic subtype in their output port.  They are still valid inputs
    # for subtype-specific consumers such as slope/aspect (DEM) tools.
    if source == "AnyRaster" and target in {
        "RasterLayer",
        "DEM",
        "ContinuousRaster",
        "CategoricalRaster",
    }:
        return True
    return False


class GISToolRegistry:
    def __init__(self, definitions: Iterable[GISToolDefinition] = ()) -> None:
        self._tools: dict[tuple[str, str], GISToolDefinition] = {}
        for definition in definitions:
            self.register(definition)

    def register(self, definition: GISToolDefinition) -> None:
        key = (definition.name, definition.version)
        if key in self._tools:
            raise ValueError(f"GIS tool already registered: {definition.name}@{definition.version}")
        self._tools[key] = definition

    def set_enabled(self, name: str, version: str, enabled: bool) -> None:
        """Update the runtime gate for a reviewed catalog release.

        The definition object is shared by the API and local executor in a
        process. Durable deployments refresh this gate from the catalog when
        constructing a worker registry.
        """
        definition = self.get(name, version)
        definition.enabled = enabled

    def get(self, name: str, version: str = "v1") -> GISToolDefinition:
        try:
            return self._tools[(name, version)]
        except KeyError as exc:
            raise UnknownGISToolError(f"GIS tool not registered: {name}@{version}") from exc

    def list(self, *, enabled_only: bool = False) -> builtins.list[GISToolDefinition]:
        values = builtins.list(self._tools.values())
        if enabled_only:
            values = [item for item in values if item.enabled]
        return sorted(values, key=lambda item: item.name)

    def search(
        self, query: str = "", *, enabled_only: bool = True
    ) -> builtins.list[GISToolDefinition]:
        needle = query.strip().lower()
        return [
            item
            for item in self.list(enabled_only=enabled_only)
            if not needle
            or needle
            in f"{item.name} {item.label} {item.description} {' '.join(item.tags)}".lower()
        ]


def _vector(
    name: str,
    label: str,
    description: str,
    inputs: list[ToolPort],
    output: ToolPort,
    params: dict,
    *,
    geometry_types: list[str] | None = None,
    backend: str = "geopandas",
    resource_class: str = "cpu_light",
) -> GISToolDefinition:
    return GISToolDefinition(
        name=name,
        label=label,
        description=description,
        category="vector",
        provider="python",
        source_algorithm_id=name,
        execution_queue="gis.default",
        input_ports=inputs,
        output_ports=[output],
        parameter_schema=params,
        supported_geometry_types=geometry_types or ["Point", "LineString", "Polygon", "Multi*"],
        supported_crs_modes=["projected", "geographic_for_non_distance"],
        execution_backend=backend,
        resource_class=resource_class,  # type: ignore[arg-type]
        risk_level="low",
        side_effect_level="creates_artifact",
        required_permissions=["gis.vector.execute"],
        handler=f"vector_tools.{name.split('.', 1)[1]}",
        tags=["vector", "geopandas"],
    )


def _raster(
    name: str,
    label: str,
    description: str,
    inputs: list[ToolPort],
    output: ToolPort,
    params: dict,
    *,
    backend: str = "rasterio",
    resource_class: str = "memory_heavy",
) -> GISToolDefinition:
    return GISToolDefinition(
        name=name,
        label=label,
        description=description,
        category="raster",
        provider="python",
        source_algorithm_id=name,
        execution_queue="gis.default",
        input_ports=inputs,
        output_ports=[output],
        parameter_schema=params,
        supported_geometry_types=["Polygon", "MultiPolygon"],
        supported_crs_modes=["projected", "geographic"],
        execution_backend=backend,
        resource_class=resource_class,  # type: ignore[arg-type]
        risk_level="low",
        side_effect_level="creates_artifact",
        required_permissions=["gis.raster.execute"],
        handler=f"raster_tools.{name.split('.', 1)[1]}",
        tags=["raster", "rasterio"],
    )


def _raster_mixed(
    name: str,
    label: str,
    description: str,
    inputs: list[ToolPort],
    output: ToolPort,
    params: dict,
    *,
    resource_class: str = "memory_heavy",
    supported_geometry_types: list[str] | None = None,
) -> GISToolDefinition:
    """Define a raster worker operation that also consumes vector inputs.

    Mixed operations intentionally remain in the raster execution family so
    the worker queue and artifact handling are deterministic, while their
    ports describe the actual vector/raster contract used by the compiler.
    """
    return GISToolDefinition(
        name=name,
        label=label,
        description=description,
        category="raster",
        provider="python",
        source_algorithm_id=name,
        execution_queue="gis.default",
        input_ports=inputs,
        output_ports=[output],
        parameter_schema=params,
        supported_geometry_types=supported_geometry_types or ["Polygon", "MultiPolygon"],
        supported_crs_modes=["projected", "geographic"],
        execution_backend="rasterio",
        resource_class=resource_class,  # type: ignore[arg-type]
        risk_level="low",
        side_effect_level="creates_artifact",
        required_permissions=["gis.raster.execute"],
        handler=f"raster_tools.{name.split('.', 1)[1]}",
        tags=["raster", "rasterio", "mixed-input"],
    )


def build_gis_tool_registry() -> GISToolRegistry:
    vector = ToolPort(name="input", data_type="AnyVector")
    polygon = ToolPort(name="mask", data_type="Polygon")
    vector_output = ToolPort(name="output", data_type="AnyVector", required=False)
    defs = [
        _vector(
            "vector.buffer",
            "缓冲区",
            "对矢量图层执行受控距离缓冲。",
            [vector],
            vector_output,
            {
                "type": "object",
                "required": ["distance"],
                "properties": {
                    "distance": {"type": "number", "exclusiveMinimum": 0},
                    "distance_unit": {"type": "string", "enum": ["m", "km", "degree"]},
                    "segments": {"type": "integer", "minimum": 1, "maximum": 64},
                    "dissolve": {"type": "boolean"},
                },
            },
        ),
        _vector(
            "vector.clip",
            "裁剪",
            "使用 Polygon 掩膜裁剪矢量图层。",
            [vector, polygon],
            vector_output,
            {"type": "object"},
        ),
        _vector(
            "vector.intersection",
            "相交",
            "计算两个矢量图层的几何交集。",
            [
                ToolPort(name="left", data_type="AnyVector"),
                ToolPort(name="right", data_type="AnyVector"),
            ],
            vector_output,
            {"type": "object"},
        ),
        _vector(
            "vector.union",
            "合并",
            "合并两个矢量图层的几何。",
            [
                ToolPort(name="left", data_type="AnyVector"),
                ToolPort(name="right", data_type="AnyVector"),
            ],
            vector_output,
            {"type": "object"},
        ),
        _vector(
            "vector.difference",
            "差集",
            "计算两个矢量图层的几何差集。",
            [
                ToolPort(name="left", data_type="AnyVector"),
                ToolPort(name="right", data_type="AnyVector"),
            ],
            vector_output,
            {"type": "object"},
        ),
        _vector(
            "vector.dissolve",
            "融合",
            "按字段融合矢量要素。",
            [vector],
            vector_output,
            {"type": "object", "properties": {"by_field": {"type": "string"}}},
        ),
        _vector(
            "vector.reproject",
            "重投影",
            "将矢量图层显式重投影到目标 CRS。",
            [vector],
            vector_output,
            {
                "type": "object",
                "required": ["target_crs"],
                "properties": {"target_crs": {"type": "string"}},
            },
        ),
        _vector(
            "vector.select_by_attribute",
            "属性筛选",
            "按受控表达式筛选矢量要素。",
            [vector],
            vector_output,
            {
                "type": "object",
                "required": ["expression"],
                "properties": {"expression": {"type": "string", "maxLength": 500}},
            },
        ),
        _vector(
            "vector.select_by_location",
            "空间筛选",
            "按空间关系筛选矢量要素。",
            [ToolPort(name="input", data_type="AnyVector"), polygon],
            vector_output,
            {
                "type": "object",
                "properties": {
                    "predicate": {
                        "type": "string",
                        "enum": ["intersects", "within", "contains", "touches", "crosses"],
                    }
                },
            },
        ),
        _vector(
            "vector.spatial_join",
            "空间连接",
            "按受控空间谓词连接两个矢量图层。",
            [
                ToolPort(name="left", data_type="AnyVector"),
                ToolPort(name="right", data_type="AnyVector"),
            ],
            vector_output,
            {
                "type": "object",
                "properties": {
                    "predicate": {
                        "type": "string",
                        "enum": ["intersects", "within", "contains", "touches", "crosses"],
                    }
                },
            },
        ),
        _vector(
            "vector.nearest",
            "最近邻",
            "计算矢量要素最近邻关系。",
            [
                ToolPort(name="left", data_type="AnyVector"),
                ToolPort(name="right", data_type="AnyVector"),
            ],
            vector_output,
            {"type": "object"},
        ),
        _vector(
            "vector.fix_geometries",
            "修复几何",
            "显式修复无效矢量几何。",
            [vector],
            vector_output,
            {"type": "object"},
        ),
        _vector(
            "vector.multipart_to_singlepart",
            "拆分多部件",
            "将多部件几何拆分为单部件要素。",
            [vector],
            vector_output,
            {"type": "object"},
        ),
        _vector(
            "vector.centroids",
            "质心",
            "将每个矢量要素转换为其质心点。",
            [vector],
            vector_output,
            {"type": "object"},
            geometry_types=["Polygon", "MultiPolygon", "LineString", "MultiLineString"],
        ),
        _vector(
            "vector.convex_hull",
            "凸包",
            "根据输入要素整体生成最小凸包面。",
            [vector],
            vector_output,
            {"type": "object"},
        ),
        _vector(
            "vector.polygon_to_line",
            "面转线",
            "将面要素边界转换为线要素并保留属性。",
            [ToolPort(name="input", data_type="AnyVector")],
            vector_output,
            {"type": "object"},
            geometry_types=["Polygon", "MultiPolygon"],
        ),
        _vector(
            "vector.points_along_lines",
            "沿线生成点",
            "按投影坐标距离沿线生成规则采样点。",
            [ToolPort(name="input", data_type="AnyVector")],
            ToolPort(
                name="output",
                data_type="Point",
                required=False,
                geometry_types=["Point"],
            ),
            {
                "type": "object",
                "required": ["interval"],
                "properties": {
                    "interval": {"type": "number", "exclusiveMinimum": 0},
                    "include_end": {"type": "boolean", "default": True},
                },
            },
            geometry_types=["LineString", "MultiLineString"],
        ),
        _vector(
            "vector.minimum_bounding_geometry",
            "最小外接几何",
            "生成整体或逐要素的包络、凸包或最小旋转矩形。",
            [vector],
            vector_output,
            {
                "type": "object",
                "properties": {
                    "geometry_type": {
                        "type": "string",
                        "enum": ["envelope", "convex_hull", "oriented_rectangle"],
                        "default": "oriented_rectangle",
                    },
                    "per_feature": {"type": "boolean", "default": False},
                },
            },
        ),
        _vector(
            "vector.voronoi",
            "泰森多边形",
            "根据至少两个唯一点生成Voronoi多边形。",
            [ToolPort(name="input", data_type="AnyVector")],
            vector_output,
            {
                "type": "object",
                "properties": {"tolerance": {"type": "number", "minimum": 0, "default": 0}},
            },
            geometry_types=["Point"],
        ),
        _vector(
            "vector.simplify",
            "简化几何",
            "使用受控容差简化矢量几何并保留拓扑。",
            [vector],
            vector_output,
            {
                "type": "object",
                "required": ["tolerance"],
                "properties": {
                    "tolerance": {"type": "number", "exclusiveMinimum": 0},
                    "preserve_topology": {"type": "boolean", "default": True},
                },
            },
        ),
        _vector(
            "vector.merge",
            "矢量合并",
            "将两个字段结构一致的矢量图层纵向合并。",
            [
                ToolPort(name="input_1", data_type="AnyVector"),
                ToolPort(name="input_2", data_type="AnyVector"),
            ],
            vector_output,
            {"type": "object"},
        ),
        _vector(
            "vector.triangulate",
            "三角剖分",
            "根据输入几何生成 Delaunay 风格三角网格。",
            [vector],
            vector_output,
            {"type": "object"},
        ),
        _vector(
            "vector.calculate_field",
            "计算字段",
            "使用安全字段表达式创建或更新字段。",
            [vector],
            vector_output,
            {
                "type": "object",
                "required": ["field", "expression"],
                "properties": {
                    "field": {"type": "string"},
                    "expression": {"type": "string", "maxLength": 500},
                },
            },
        ),
        _vector(
            "vector.mean_center",
            "平均中心",
            "计算投影坐标下要素质心的加权或非加权平均中心。",
            [vector],
            vector_output,
            {
                "type": "object",
                "properties": {"weight_field": {"type": "string"}},
            },
        ),
        _vector(
            "vector.central_feature",
            "中心要素",
            "选择最接近要素平均中心的原始要素。",
            [vector],
            vector_output,
            {
                "type": "object",
                "properties": {"weight_field": {"type": "string"}},
            },
        ),
        _vector(
            "vector.standard_deviation_ellipse",
            "标准差椭圆",
            "计算要素空间分布的方向、中心及标准差椭圆。",
            [vector],
            vector_output,
            {
                "type": "object",
                "properties": {
                    "weight_field": {"type": "string"},
                    "standard_deviations": {
                        "type": "number",
                        "exclusiveMinimum": 0,
                        "maximum": 3,
                        "default": 1,
                    },
                },
            },
        ),
        _vector(
            "vector.nearest_neighbor_index",
            "平均最近邻指数",
            "计算投影坐标下的平均最近邻距离及最近邻比率。",
            [vector],
            ToolPort(name="output", data_type="Table", required=False),
            {"type": "object"},
        ),
        _vector(
            "vector.moran_i",
            "全局 Moran's I",
            "基于可复现 k 最近邻二值权重计算全局空间自相关统计量。",
            [vector],
            ToolPort(name="output", data_type="Table", required=False),
            {
                "type": "object",
                "required": ["value_field"],
                "properties": {
                    "value_field": {"type": "string", "minLength": 1},
                    "neighbors": {"type": "integer", "minimum": 1, "maximum": 64, "default": 8},
                },
            },
            geometry_types=["Point", "Polygon", "MultiPolygon"],
            resource_class="memory_heavy",
        ),
        _vector(
            "vector.hotspot_gi_star",
            "热点分析 Gi*",
            "使用可复现 k 最近邻二值权重为要素写入 Getis-Ord Gi* 热点分类。",
            [vector],
            vector_output,
            {
                "type": "object",
                "required": ["value_field"],
                "properties": {
                    "value_field": {"type": "string", "minLength": 1},
                    "neighbors": {"type": "integer", "minimum": 1, "maximum": 64, "default": 8},
                    "critical_z": {"type": "number", "exclusiveMinimum": 0, "default": 1.96},
                },
            },
            geometry_types=["Point", "Polygon", "MultiPolygon"],
            resource_class="memory_heavy",
        ),
        _vector(
            "vector.local_moran_i",
            "局部 Moran / LISA",
            "基于可复现 k 最近邻权重计算局部 Moran 指标并标注高高、低低等聚类。",
            [vector],
            vector_output,
            {
                "type": "object",
                "required": ["value_field"],
                "properties": {
                    "value_field": {"type": "string", "minLength": 1},
                    "neighbors": {"type": "integer", "minimum": 1, "maximum": 64, "default": 8},
                    "critical_z": {"type": "number", "exclusiveMinimum": 0, "default": 1.96},
                },
            },
            geometry_types=["Point", "Polygon", "MultiPolygon"],
            resource_class="memory_heavy",
        ),
        _vector(
            "vector.weighted_site_score",
            "多因子选址评分",
            "对候选要素按显式权重进行最小-最大标准化、加权求和和排名。",
            [ToolPort(name="candidates", data_type="AnyVector")],
            vector_output,
            {
                "type": "object",
                "required": ["weights"],
                "properties": {
                    "weights": {
                        "type": "object",
                        "minProperties": 1,
                        "additionalProperties": {"type": "number", "minimum": 0},
                    },
                    "higher_is_better": {
                        "type": "object",
                        "additionalProperties": {"type": "boolean"},
                        "default": {},
                    },
                },
            },
            geometry_types=["Point", "Polygon", "MultiPolygon"],
        ),
        _vector(
            "vector.network_shortest_path",
            "网络最短路径",
            "将起终点吸附到线网络并按线段长度计算最短路径。",
            [
                ToolPort(
                    name="network",
                    data_type="LineString",
                    geometry_types=["LineString", "MultiLineString"],
                ),
                ToolPort(name="origins", data_type="AnyVector", geometry_types=["Point"]),
                ToolPort(name="destinations", data_type="AnyVector", geometry_types=["Point"]),
            ],
            ToolPort(name="output", data_type="LineString", required=False),
            {
                "type": "object",
                "properties": {
                    "snap_tolerance": {"type": ["number", "null"], "exclusiveMinimum": 0}
                },
            },
            geometry_types=["LineString", "MultiLineString", "Point"],
            resource_class="memory_heavy",
        ),
        _vector(
            "vector.network_service_area",
            "网络服务区",
            "从一个或多个起点提取给定网络距离内可达的完整线段。",
            [
                ToolPort(
                    name="network",
                    data_type="LineString",
                    geometry_types=["LineString", "MultiLineString"],
                ),
                ToolPort(name="origins", data_type="AnyVector", geometry_types=["Point"]),
            ],
            ToolPort(name="output", data_type="LineString", required=False),
            {
                "type": "object",
                "required": ["max_distance"],
                "properties": {
                    "max_distance": {"type": "number", "exclusiveMinimum": 0}
                },
            },
            geometry_types=["LineString", "MultiLineString", "Point"],
            resource_class="memory_heavy",
        ),
        _vector(
            "vector.statistics",
            "矢量统计",
            "按字段计算受控统计结果。",
            [vector],
            ToolPort(name="output", data_type="Table", required=False),
            {"type": "object"},
        ),
    ]
    raster = ToolPort(name="input", data_type="AnyRaster")
    raster_output = ToolPort(name="output", data_type="AnyRaster", required=False)
    defs.extend(
        [
            _raster(
                "raster.clip",
                "栅格裁剪",
                "使用 Polygon 掩膜裁剪栅格。",
                [raster, polygon],
                raster_output,
                {
                    "type": "object",
                    "properties": {
                        "crop": {"type": "boolean"},
                        "all_touched": {"type": "boolean"},
                        "nodata": {"type": ["number", "null"]},
                    },
                },
            ),
            _raster(
                "raster.reproject",
                "栅格重投影",
                "显式重投影栅格并记录目标网格。",
                [raster],
                raster_output,
                {
                    "type": "object",
                    "required": ["target_crs"],
                    "properties": {
                        "target_crs": {"type": "string"},
                        "resolution": {"type": "number", "exclusiveMinimum": 0},
                        "resampling": {
                            "type": "string",
                            "enum": ["nearest", "bilinear", "cubic", "average"],
                        },
                    },
                },
            ),
            _raster(
                "raster.resample",
                "栅格重采样",
                "使用受控方法统一栅格分辨率。",
                [raster],
                raster_output,
                {
                    "type": "object",
                    "properties": {
                        "resolution": {"type": "number", "exclusiveMinimum": 0},
                        "resampling": {
                            "type": "string",
                            "enum": ["nearest", "bilinear", "cubic", "average"],
                        },
                    },
                },
            ),
            _raster(
                "raster.calculate",
                "栅格计算",
                "使用安全表达式计算栅格。",
                [raster],
                raster_output,
                {
                    "type": "object",
                    "required": ["expression"],
                    "properties": {"expression": {"type": "string", "maxLength": 500}},
                },
            ),
            _raster(
                "raster.slope",
                "坡度",
                "基于 DEM 计算坡度栅格。",
                [ToolPort(name="dem", data_type="DEM")],
                raster_output,
                {
                    "type": "object",
                    "properties": {"unit": {"type": "string", "enum": ["degree", "percent"]}},
                },
            ),
            _raster(
                "raster.aspect",
                "坡向",
                "基于 DEM 计算坡向栅格。",
                [ToolPort(name="dem", data_type="DEM")],
                raster_output,
                {"type": "object"},
            ),
            _raster(
                "raster.hillshade",
                "地形晕渲",
                "根据 DEM 和太阳位置生成地形晕渲栅格。",
                [ToolPort(name="dem", data_type="DEM")],
                raster_output,
                {
                    "type": "object",
                    "properties": {
                        "azimuth": {
                            "type": "number",
                            "minimum": 0,
                            "maximum": 360,
                            "default": 315,
                        },
                        "altitude": {
                            "type": "number",
                            "minimum": 0,
                            "maximum": 90,
                            "default": 45,
                        },
                        "z_factor": {
                            "type": "number",
                            "exclusiveMinimum": 0,
                            "default": 1,
                        },
                    },
                },
            ),
            _raster(
                "raster.normalize",
                "栅格归一化",
                "将连续栅格按有效像元范围归一化到目标区间。",
                [raster],
                raster_output,
                {
                    "type": "object",
                    "properties": {
                        "min": {"type": ["number", "null"]},
                        "max": {"type": ["number", "null"]},
                        "target_min": {"type": "number", "default": 0},
                        "target_max": {"type": "number", "default": 1},
                        "nodata": {"type": "number", "default": -9999},
                    },
                },
            ),
            _raster(
                "raster.focal_statistics",
                "邻域统计",
                "对栅格滑动窗口执行均值、中位数、最小、最大或求和统计。",
                [raster],
                raster_output,
                {
                    "type": "object",
                    "properties": {
                        "size": {"type": "integer", "minimum": 3, "maximum": 31, "default": 3},
                        "statistic": {
                            "type": "string",
                            "enum": ["mean", "median", "min", "max", "sum"],
                            "default": "mean",
                        },
                        "nodata": {"type": "number"},
                    },
                },
                resource_class="memory_heavy",
            ),
            _raster(
                "raster.fill_nodata",
                "填充 NoData",
                "使用邻域插值填充栅格 NoData 像元。",
                [raster],
                raster_output,
                {
                    "type": "object",
                    "properties": {
                        "max_distance": {"type": "number", "exclusiveMinimum": 0, "default": 100},
                        "smoothing": {"type": "integer", "minimum": 0, "maximum": 10, "default": 0},
                    },
                },
            ),
            _raster(
                "raster.mosaic",
                "栅格镶嵌",
                "将两个网格一致的栅格按有效像元进行镶嵌。",
                [
                    ToolPort(name="raster_1", data_type="AnyRaster"),
                    ToolPort(name="raster_2", data_type="AnyRaster"),
                ],
                raster_output,
                {"type": "object"},
            ),
            _raster(
                "raster.stack_bands",
                "波段堆叠",
                "将两个至四个网格一致的栅格堆叠为多波段栅格。",
                [
                    ToolPort(name="raster_1", data_type="AnyRaster"),
                    ToolPort(name="raster_2", data_type="AnyRaster"),
                    ToolPort(name="raster_3", data_type="AnyRaster", required=False),
                    ToolPort(name="raster_4", data_type="AnyRaster", required=False),
                ],
                raster_output,
                {"type": "object"},
            ),
            _raster(
                "raster.curvature",
                "曲率",
                "根据 DEM 二阶导数计算简化地形曲率。",
                [ToolPort(name="dem", data_type="DEM")],
                raster_output,
                {"type": "object"},
            ),
            _raster(
                "raster.tpi",
                "地形位置指数",
                "计算 DEM 像元相对邻域均值的地形位置指数。",
                [ToolPort(name="dem", data_type="DEM")],
                raster_output,
                {
                    "type": "object",
                    "properties": {
                        "size": {"type": "integer", "minimum": 3, "maximum": 31, "default": 3}
                    },
                },
            ),
            _raster(
                "raster.tri",
                "地形起伏指数",
                "计算 DEM 邻域高程差的均方根地形起伏指数。",
                [ToolPort(name="dem", data_type="DEM")],
                raster_output,
                {
                    "type": "object",
                    "properties": {
                        "size": {"type": "integer", "minimum": 3, "maximum": 31, "default": 3}
                    },
                },
            ),
            _raster(
                "raster.roughness",
                "地形粗糙度",
                "计算 DEM 邻域最大高程与最小高程之差。",
                [ToolPort(name="dem", data_type="DEM")],
                raster_output,
                {
                    "type": "object",
                    "properties": {
                        "size": {"type": "integer", "minimum": 3, "maximum": 31, "default": 3}
                    },
                },
            ),
            _raster_mixed(
                "raster.zonal_statistics",
                "分区统计",
                "按面分区统计栅格的有效像元值，并将结果写入面图层字段。",
                [
                    ToolPort(name="raster", data_type="AnyRaster"),
                    ToolPort(
                        name="zones",
                        data_type="Polygon",
                        geometry_types=["Polygon", "MultiPolygon"],
                    ),
                ],
                ToolPort(name="output", data_type="AnyVector", required=False),
                {
                    "type": "object",
                    "properties": {
                        "statistics": {
                            "type": "array",
                            "items": {
                                "type": "string",
                                "enum": ["count", "min", "max", "mean", "sum"],
                            },
                            "minItems": 1,
                            "maxItems": 5,
                            "default": ["count", "min", "max", "mean", "sum"],
                        },
                        "field_prefix": {
                            "type": "string",
                            "maxLength": 20,
                            "default": "r_",
                        },
                        "all_touched": {"type": "boolean", "default": False},
                    },
                },
                resource_class="memory_heavy",
            ),
            _raster_mixed(
                "raster.rasterize_vector",
                "矢量栅格化",
                "将点、线或面要素烧录到模板栅格的统一网格。",
                [
                    ToolPort(name="vector", data_type="AnyVector"),
                    ToolPort(name="template", data_type="AnyRaster"),
                ],
                raster_output,
                {
                    "type": "object",
                    "properties": {
                        "value_field": {"type": ["string", "null"]},
                        "default_value": {"type": "number", "default": 1},
                        "fill": {"type": "number", "default": 0},
                        "all_touched": {"type": "boolean", "default": False},
                        "nodata": {"type": ["number", "null"]},
                    },
                },
            ),
            _raster(
                "raster.proximity",
                "栅格距离",
                "计算每个有效像元到指定目标像元的欧氏距离。",
                [raster],
                raster_output,
                {
                    "type": "object",
                    "properties": {
                        "target_values": {
                            "type": "array",
                            "items": {"type": "number"},
                            "minItems": 1,
                            "default": [1],
                        },
                        "nodata": {"type": ["number", "null"]},
                    },
                },
                resource_class="memory_heavy",
            ),
            _raster_mixed(
                "raster.cost_distance",
                "成本距离",
                "基于正成本栅格和一个或多个起点计算八邻域累计最小成本距离。",
                [
                    ToolPort(name="cost", data_type="AnyRaster"),
                    ToolPort(name="origins", data_type="Point", geometry_types=["Point"]),
                ],
                raster_output,
                {
                    "type": "object",
                    "properties": {
                        "max_cost": {"type": ["number", "null"], "exclusiveMinimum": 0},
                        "nodata": {"type": "number", "default": -9999},
                    },
                },
                resource_class="memory_heavy",
                supported_geometry_types=["Point"],
            ),
            _raster_mixed(
                "raster.least_cost_path",
                "最小成本路径",
                "在正成本栅格上追踪起点到目标点的八邻域累计最小成本路径并输出线。",
                [
                    ToolPort(name="cost", data_type="AnyRaster"),
                    ToolPort(name="origins", data_type="Point", geometry_types=["Point"]),
                    ToolPort(name="destination", data_type="Point", geometry_types=["Point"]),
                ],
                ToolPort(name="output", data_type="LineString", required=False),
                {
                    "type": "object",
                    "properties": {
                        "max_cost": {"type": ["number", "null"], "exclusiveMinimum": 0},
                    },
                },
                resource_class="memory_heavy",
                supported_geometry_types=["Point"],
            ),
            _raster_mixed(
                "raster.kernel_density",
                "核密度估计",
                "使用投影坐标点和高斯核生成连续密度栅格。",
                [
                    ToolPort(name="points", data_type="Point", geometry_types=["Point"]),
                    ToolPort(name="template", data_type="AnyRaster"),
                ],
                raster_output,
                {
                    "type": "object",
                    "properties": {
                        "bandwidth": {"type": "number", "exclusiveMinimum": 0, "default": 100},
                        "weight_field": {"type": ["string", "null"]},
                        "nodata": {"type": "number", "default": -9999},
                    },
                },
                resource_class="memory_heavy",
                supported_geometry_types=["Point"],
            ),
            _raster_mixed(
                "raster.kriging_interpolation",
                "普通克里金插值",
                "使用球状、指数或高斯变异函数进行有界普通克里金插值。",
                [
                    ToolPort(name="points", data_type="Point", geometry_types=["Point"]),
                    ToolPort(name="template", data_type="AnyRaster"),
                ],
                raster_output,
                {
                    "type": "object",
                    "required": ["value_field"],
                    "properties": {
                        "value_field": {"type": "string", "minLength": 1},
                        "variogram": {
                            "type": "string",
                            "enum": ["spherical", "exponential", "gaussian"],
                            "default": "spherical",
                        },
                        "range": {"type": "number", "exclusiveMinimum": 0},
                        "sill": {"type": "number", "exclusiveMinimum": 0},
                        "nugget": {"type": "number", "minimum": 0, "default": 0},
                        "neighbors": {"type": "integer", "minimum": 3, "maximum": 64},
                        "nodata": {"type": "number", "default": -9999},
                    },
                },
                resource_class="memory_heavy",
                supported_geometry_types=["Point"],
            ),
            _raster_mixed(
                "raster.idw_interpolation",
                "反距离权重插值",
                "将点图层数值字段插值到模板栅格网格。",
                [
                    ToolPort(name="points", data_type="Point", geometry_types=["Point"]),
                    ToolPort(name="template", data_type="AnyRaster"),
                ],
                raster_output,
                {
                    "type": "object",
                    "required": ["value_field"],
                    "properties": {
                        "value_field": {"type": "string", "minLength": 1},
                        "power": {"type": "number", "exclusiveMinimum": 0, "default": 2},
                        "radius": {"type": ["number", "null"], "exclusiveMinimum": 0},
                        "min_points": {"type": "integer", "minimum": 1, "default": 1},
                        "nodata": {"type": "number", "default": -9999},
                    },
                },
                resource_class="memory_heavy",
                supported_geometry_types=["Point"],
            ),
            _raster_mixed(
                "raster.nearest_interpolation",
                "最近邻插值",
                "使用最近的有效采样点值生成连续栅格。",
                [
                    ToolPort(name="points", data_type="Point", geometry_types=["Point"]),
                    ToolPort(name="template", data_type="AnyRaster"),
                ],
                raster_output,
                {
                    "type": "object",
                    "required": ["value_field"],
                    "properties": {
                        "value_field": {"type": "string", "minLength": 1},
                        "nodata": {"type": "number", "default": -9999},
                    },
                },
                resource_class="memory_heavy",
                supported_geometry_types=["Point"],
            ),
            _raster_mixed(
                "raster.tin_interpolation",
                "TIN 线性插值",
                "基于 Delaunay 三角网执行线性插值，凸包外输出 NoData。",
                [
                    ToolPort(name="points", data_type="Point", geometry_types=["Point"]),
                    ToolPort(name="template", data_type="AnyRaster"),
                ],
                raster_output,
                {
                    "type": "object",
                    "required": ["value_field"],
                    "properties": {
                        "value_field": {"type": "string", "minLength": 1},
                        "nodata": {"type": "number", "default": -9999},
                    },
                },
                resource_class="memory_heavy",
                supported_geometry_types=["Point"],
            ),
            _raster_mixed(
                "raster.rbf_interpolation",
                "径向基函数插值",
                "使用受控径向基核函数生成平滑插值表面。",
                [
                    ToolPort(name="points", data_type="Point", geometry_types=["Point"]),
                    ToolPort(name="template", data_type="AnyRaster"),
                ],
                raster_output,
                {
                    "type": "object",
                    "required": ["value_field"],
                    "properties": {
                        "value_field": {"type": "string", "minLength": 1},
                        "kernel": {
                            "type": "string",
                            "enum": ["linear", "thin_plate_spline", "cubic"],
                            "default": "thin_plate_spline",
                        },
                        "smoothing": {"type": "number", "minimum": 0, "default": 0},
                        "neighbors": {"type": ["integer", "null"], "minimum": 3},
                        "nodata": {"type": "number", "default": -9999},
                    },
                },
                resource_class="memory_heavy",
                supported_geometry_types=["Point"],
            ),
            _raster(
                "raster.fill_sinks",
                "洼地填充",
                "使用 Priority-Flood 填平 DEM 内部洼地，为水文分析准备无洼地高程。",
                [ToolPort(name="dem", data_type="DEM")],
                raster_output,
                {
                    "type": "object",
                    "properties": {"nodata": {"type": ["number", "null"]}},
                },
                resource_class="memory_heavy",
            ),
            _raster(
                "raster.flow_direction_d8",
                "D8 流向",
                "从投影 DEM 计算 ESRI 编码的八邻域最陡下降流向。",
                [ToolPort(name="dem", data_type="DEM")],
                ToolPort(name="output", data_type="CategoricalRaster", required=False),
                {"type": "object"},
                resource_class="memory_heavy",
            ),
            _raster(
                "raster.flow_accumulation",
                "流量累积",
                "根据 ESRI D8 流向累计每个像元的上游汇入像元数量。",
                [ToolPort(name="flow_direction", data_type="CategoricalRaster")],
                raster_output,
                {
                    "type": "object",
                    "properties": {"nodata": {"type": "number", "default": -9999}},
                },
                resource_class="memory_heavy",
            ),
            _raster(
                "raster.polygonize",
                "栅格转面",
                "将分类栅格中选定的值转换为面要素。",
                [raster],
                ToolPort(name="output", data_type="AnyVector", required=False),
                {
                    "type": "object",
                    "properties": {
                        "values": {
                            "type": ["array", "null"],
                            "items": {"type": "number"},
                        }
                    },
                },
            ),
            _raster(
                "raster.weighted_overlay",
                "多因子加权叠加",
                "对已完成 CRS、分辨率和网格对齐的栅格因子执行权重叠加。",
                [
                    ToolPort(name="raster_1", data_type="AnyRaster"),
                    ToolPort(name="raster_2", data_type="AnyRaster"),
                    ToolPort(name="raster_3", data_type="AnyRaster", required=False),
                    ToolPort(name="raster_4", data_type="AnyRaster", required=False),
                ],
                raster_output,
                {
                    "type": "object",
                    "required": ["weights"],
                    "properties": {
                        "weights": {
                            "type": "array",
                            "items": {"type": "number", "minimum": 0, "maximum": 1},
                            "minItems": 2,
                            "maxItems": 4,
                            "default": [0.5, 0.5],
                            "description": "按 raster_1 至 raster_4 顺序填写，权重总和必须为 1。",
                        },
                        "nodata": {"type": ["number", "null"]},
                        "require_normalized": {
                            "type": "boolean",
                            "default": False,
                            "description": "启用后要求每个因子有效像元均在 0 到 1 范围。",
                        },
                    },
                },
                resource_class="memory_heavy",
            ),
            _raster(
                "raster.statistics",
                "栅格统计",
                "计算栅格统计指标。",
                [raster],
                ToolPort(name="output", data_type="Table", required=False),
                {"type": "object"},
            ),
            _raster(
                "raster.reclassify",
                "栅格重分类",
                "按受控规则重分类栅格。",
                [raster],
                raster_output,
                {"type": "object"},
            ),
            _raster(
                "raster.mask",
                "栅格掩膜",
                "使用掩膜应用栅格 NoData。",
                [raster, polygon],
                raster_output,
                {"type": "object"},
            ),
        ]
    )
    return GISToolRegistry(defs)


gis_tool_registry = build_gis_tool_registry()
