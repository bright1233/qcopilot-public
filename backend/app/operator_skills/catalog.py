from __future__ import annotations

from typing import Any

from app.operator_skills.schemas import (
    InvocationConstraints,
    OperatorDefinition,
    SkillDefinition,
)


def _schema(required: list[str], properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "required": required,
        "additionalProperties": False,
        "properties": properties,
    }


_LAYER_ID = {"type": "string", "minLength": 1, "maxLength": 128}
_OUTPUT = {
    "type": "object",
    "properties": {
        "workflow_run_id": {"type": "string"},
        "status": {"type": "string"},
        "artifacts": {"type": "object"},
    },
}


def build_operator_definitions() -> list[OperatorDefinition]:
    vector_permission = ["gis.vector.execute"]
    raster_permission = ["gis.raster.execute"]
    return [
        OperatorDefinition(
            id="data.normalize_vector_crs",
            mcp_name="operator.data.normalize_vector_crs",
            display_name="矢量坐标系标准化",
            description="将项目矢量图层重投影到指定 CRS，作为后续距离或叠加分析的受控输入。",
            category="data_input",
            workflow_tool_name="vector.reproject",
            input_schema=_schema(
                ["input_layer_id", "target_crs"],
                {"input_layer_id": _LAYER_ID, "target_crs": {"type": "string"}},
            ),
            output_schema=_OUTPUT,
            input_bindings={"input_layer_id": "input"},
            parameter_names=["target_crs"],
            constraints=InvocationConstraints(
                supported_geometry_types=["Point", "LineString", "Polygon", "Multi*"],
                supported_crs_modes=["projected", "geographic"],
                required_permissions=vector_permission,
            ),
            tags=["input", "crs", "reproject"],
        ),
        OperatorDefinition(
            id="preprocess.fix_geometries",
            mcp_name="operator.preprocess.fix_geometries",
            display_name="无效几何修复",
            description="修复自相交、环方向等无效矢量几何，并生成可追溯的新产物。",
            category="preprocessing",
            workflow_tool_name="vector.fix_geometries",
            input_schema=_schema(["input_layer_id"], {"input_layer_id": _LAYER_ID}),
            output_schema=_OUTPUT,
            input_bindings={"input_layer_id": "input"},
            constraints=InvocationConstraints(required_permissions=vector_permission),
            tags=["geometry", "repair", "preprocessing"],
        ),
        OperatorDefinition(
            id="preprocess.resample_raster",
            mcp_name="operator.preprocess.resample_raster",
            display_name="栅格重采样",
            description="按指定分辨率和方法统一栅格网格。",
            category="preprocessing",
            workflow_tool_name="raster.resample",
            input_schema=_schema(
                ["input_layer_id", "resolution"],
                {
                    "input_layer_id": _LAYER_ID,
                    "resolution": {"type": "number", "exclusiveMinimum": 0},
                    "resampling": {
                        "type": "string",
                        "enum": ["nearest", "bilinear", "cubic", "average"],
                        "default": "bilinear",
                    },
                },
            ),
            output_schema=_OUTPUT,
            input_bindings={"input_layer_id": "input"},
            parameter_names=["resolution", "resampling"],
            constraints=InvocationConstraints(required_permissions=raster_permission),
            tags=["raster", "resample", "grid"],
        ),
        OperatorDefinition(
            id="geology.fault_influence_zone",
            mcp_name="operator.geology.fault_influence_zone",
            display_name="断层影响范围建模",
            description="基于断层线构建指定距离的影响范围面，可作为找矿预测约束因子。",
            category="geological_modeling",
            workflow_tool_name="vector.buffer",
            input_schema=_schema(
                ["input_layer_id", "distance"],
                {
                    "input_layer_id": _LAYER_ID,
                    "distance": {"type": "number", "exclusiveMinimum": 0, "maximum": 10000000},
                    "distance_unit": {"type": "string", "enum": ["m", "km", "degree"]},
                    "segments": {"type": "integer", "minimum": 1, "maximum": 64},
                    "dissolve": {"type": "boolean"},
                },
            ),
            output_schema=_OUTPUT,
            input_bindings={"input_layer_id": "input"},
            parameter_names=["distance", "distance_unit", "segments", "dissolve"],
            constraints=InvocationConstraints(
                supported_geometry_types=["LineString", "MultiLineString"],
                supported_crs_modes=["projected"],
                required_permissions=vector_permission,
            ),
            tags=["geology", "fault", "buffer", "prospectivity"],
        ),
        OperatorDefinition(
            id="geology.extract_geochemical_anomaly",
            mcp_name="operator.geology.extract_geochemical_anomaly",
            display_name="地球化学异常提取",
            description="按受控字段表达式提取 Au 等元素异常要素。",
            category="geological_modeling",
            workflow_tool_name="vector.select_by_attribute",
            input_schema=_schema(
                ["input_layer_id", "expression"],
                {
                    "input_layer_id": _LAYER_ID,
                    "expression": {"type": "string", "minLength": 1, "maxLength": 500},
                },
            ),
            output_schema=_OUTPUT,
            input_bindings={"input_layer_id": "input"},
            parameter_names=["expression"],
            constraints=InvocationConstraints(required_permissions=vector_permission),
            tags=["geology", "geochemistry", "anomaly", "filter"],
        ),
        OperatorDefinition(
            id="geology.merge_stratigraphic_units",
            mcp_name="operator.geology.merge_stratigraphic_units",
            display_name="地层单元融合",
            description="按地层或层位字段融合面要素，形成二维地层单元模型。",
            category="geological_modeling",
            workflow_tool_name="vector.dissolve",
            input_schema=_schema(
                ["input_layer_id", "by_field"],
                {"input_layer_id": _LAYER_ID, "by_field": {"type": "string", "minLength": 1}},
            ),
            output_schema=_OUTPUT,
            input_bindings={"input_layer_id": "input"},
            parameter_names=["by_field"],
            constraints=InvocationConstraints(required_permissions=vector_permission),
            tags=["geology", "stratigraphy", "dissolve", "2d-model"],
        ),
        OperatorDefinition(
            id="spatial.buffer",
            mcp_name="operator.spatial.buffer",
            display_name="空间缓冲",
            description="对矢量要素执行受控距离缓冲。",
            category="spatial_analysis",
            workflow_tool_name="vector.buffer",
            input_schema=_schema(
                ["input_layer_id", "distance"],
                {
                    "input_layer_id": _LAYER_ID,
                    "distance": {"type": "number", "exclusiveMinimum": 0, "maximum": 10000000},
                    "distance_unit": {"type": "string", "enum": ["m", "km", "degree"]},
                    "segments": {"type": "integer", "minimum": 1, "maximum": 64},
                    "dissolve": {"type": "boolean"},
                },
            ),
            output_schema=_OUTPUT,
            input_bindings={"input_layer_id": "input"},
            parameter_names=["distance", "distance_unit", "segments", "dissolve"],
            constraints=InvocationConstraints(required_permissions=vector_permission),
            tags=["spatial", "buffer"],
        ),
        OperatorDefinition(
            id="spatial.intersection",
            mcp_name="operator.spatial.intersection",
            display_name="空间相交",
            description="计算两个矢量图层的几何交集。",
            category="spatial_analysis",
            workflow_tool_name="vector.intersection",
            input_schema=_schema(
                ["left_layer_id", "right_layer_id"],
                {"left_layer_id": _LAYER_ID, "right_layer_id": _LAYER_ID},
            ),
            output_schema=_OUTPUT,
            input_bindings={"left_layer_id": "left", "right_layer_id": "right"},
            constraints=InvocationConstraints(required_permissions=vector_permission),
            tags=["spatial", "overlay", "intersection"],
        ),
        OperatorDefinition(
            id="spatial.clip_vector",
            mcp_name="operator.spatial.clip_vector",
            display_name="矢量裁剪",
            description="使用面掩膜裁剪目标矢量图层。",
            category="spatial_analysis",
            workflow_tool_name="vector.clip",
            input_schema=_schema(
                ["input_layer_id", "mask_layer_id"],
                {"input_layer_id": _LAYER_ID, "mask_layer_id": _LAYER_ID},
            ),
            output_schema=_OUTPUT,
            input_bindings={"input_layer_id": "input", "mask_layer_id": "mask"},
            constraints=InvocationConstraints(required_permissions=vector_permission),
            tags=["spatial", "clip", "mask"],
        ),
        OperatorDefinition(
            id="spatial.terrain_slope",
            mcp_name="operator.spatial.terrain_slope",
            display_name="DEM 坡度分析",
            description="根据 DEM 计算坡度栅格。",
            category="spatial_analysis",
            workflow_tool_name="raster.slope",
            input_schema=_schema(
                ["dem_layer_id"],
                {
                    "dem_layer_id": _LAYER_ID,
                    "unit": {"type": "string", "enum": ["degree", "percent"]},
                },
            ),
            output_schema=_OUTPUT,
            input_bindings={"dem_layer_id": "dem"},
            parameter_names=["unit"],
            constraints=InvocationConstraints(required_permissions=raster_permission),
            tags=["spatial", "terrain", "dem", "slope"],
        ),
        OperatorDefinition(
            id="visualization.layer_statistics",
            mcp_name="operator.visualization.layer_statistics",
            display_name="结果图层统计摘要",
            description="计算结果图层统计信息，为地图渲染、图表与结果说明提供摘要。",
            category="visualization",
            workflow_tool_name="vector.statistics",
            input_schema=_schema(["input_layer_id"], {"input_layer_id": _LAYER_ID}),
            output_schema=_OUTPUT,
            input_bindings={"input_layer_id": "input"},
            constraints=InvocationConstraints(required_permissions=vector_permission),
            tags=["visualization", "statistics", "summary"],
        ),
        OperatorDefinition(
            id="quality.geometry_repair",
            mcp_name="operator.quality.geometry_repair",
            display_name="几何质量修复",
            description="在建模前执行几何质量修复，并保留质量控制产物与来源信息。",
            category="quality_control",
            workflow_tool_name="vector.fix_geometries",
            input_schema=_schema(["input_layer_id"], {"input_layer_id": _LAYER_ID}),
            output_schema=_OUTPUT,
            input_bindings={"input_layer_id": "input"},
            constraints=InvocationConstraints(required_permissions=vector_permission),
            tags=["quality", "geometry", "validation"],
        ),
    ]


def build_skill_definitions() -> list[SkillDefinition]:
    return [
        SkillDefinition(
            id="geology.prospectivity_screening",
            name="断层—地化异常找矿远景筛选",
            description="标准化断层坐标系、构建影响区、提取地化异常并进行空间叠加。",
            match_terms=["找矿", "成矿预测", "远景区", "断层", "地化异常", "au异常"],
            operator_sequence=[
                "data.normalize_vector_crs",
                "geology.fault_influence_zone",
                "geology.extract_geochemical_anomaly",
                "spatial.intersection",
            ],
            required_layer_roles=["fault", "anomaly"],
            optional_parameters={"distance": 2000.0, "expression": "Au > 100"},
            expected_checks=["all_nodes_completed", "output_artifact_present", "project_scope"],
            priority=100,
        ),
        SkillDefinition(
            id="geology.fault_influence_analysis",
            name="断层影响范围分析",
            description="识别断层图层、补全距离与坐标系参数并生成影响范围。",
            match_terms=["断层缓冲", "断层影响", "影响范围", "构造缓冲"],
            operator_sequence=["data.normalize_vector_crs", "geology.fault_influence_zone"],
            required_layer_roles=["fault"],
            optional_parameters={"distance": 1000.0},
            expected_checks=["all_nodes_completed", "output_artifact_present", "project_scope"],
            priority=80,
        ),
        SkillDefinition(
            id="geology.stratigraphic_unit_modeling",
            name="二维地层单元建模",
            description="修复地层面几何并按地层字段融合，形成标准化二维地层单元。",
            match_terms=["地层建模", "地层单元", "层位融合", "二维地质建模"],
            operator_sequence=["preprocess.fix_geometries", "geology.merge_stratigraphic_units"],
            required_layer_roles=["stratigraphy"],
            expected_checks=["all_nodes_completed", "output_artifact_present", "project_scope"],
            priority=90,
        ),
        SkillDefinition(
            id="spatial.terrain_slope_analysis",
            name="地形坡度分析",
            description="识别 DEM 并计算坡度结果。",
            match_terms=["坡度", "地形分析", "dem分析", "terrain slope"],
            operator_sequence=["spatial.terrain_slope"],
            required_layer_roles=["dem"],
            optional_parameters={"unit": "degree"},
            expected_checks=["all_nodes_completed", "output_artifact_present", "project_scope"],
            priority=70,
        ),
        SkillDefinition(
            id="spatial.vector_clip",
            name="矢量范围裁剪",
            description="识别目标图层与面掩膜，生成裁剪结果。",
            match_terms=["矢量裁剪", "范围裁剪", "按区域裁剪", "clip"],
            operator_sequence=["spatial.clip_vector"],
            required_layer_roles=["input", "mask"],
            expected_checks=["all_nodes_completed", "output_artifact_present", "project_scope"],
            priority=60,
        ),
    ]
