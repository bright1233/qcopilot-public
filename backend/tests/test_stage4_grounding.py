from app.data_query.crs import CRSResolver
from app.data_query.intent import QueryIntentParser
from app.data_query.resolver import DataSourceResolver
from app.data_query.retriever import SchemaRetriever


def test_query_intent_parser_extracts_attribute_filter() -> None:
    intent = QueryIntentParser().parse("查询Au大于100ppb的化探点", project_id="project_001")
    assert intent.query_type == "attribute"
    assert intent.target_entities == ["geochem_samples"]
    assert intent.filters[0].field_hint == "au_ppb"
    assert intent.filters[0].operator == "gt"
    assert intent.filters[0].unit == "ppb"


def test_schema_retriever_limits_grounding_to_relevant_table() -> None:
    intent = QueryIntentParser().parse("查询Au大于100ppb的化探点", project_id="project_001")
    result = SchemaRetriever().retrieve(intent, "stage4-postgis-local")
    assert [table.table for table in result.tables] == ["geochem_samples"]
    assert {column.column for column in result.tables[0].columns} >= {"id", "au_ppb"}
    assert "deposits" not in {table.table for table in result.tables}


def test_resolver_requires_map_extent_for_bbox_and_resolves_metric_distance() -> None:
    parser = QueryIntentParser()
    resolver = DataSourceResolver()

    bbox = parser.parse("当前地图范围内的所有金矿床", project_id="project_001")
    missing_extent = resolver.resolve(bbox)
    assert missing_extent.ambiguity is True
    assert "map extent" in (missing_extent.ambiguity_reason or "")

    distance = parser.parse("查询金矿床附近2公里内的断层", project_id="project_001")
    resolved = resolver.resolve(distance)
    assert resolved.ambiguity is False
    assert resolved.geometry_context["crs_resolution"]["target_srid"] == 3857
    assert resolved.geometry_context["crs_resolution"]["distance_meters"] == 2000


def test_crs_resolver_rejects_distance_in_geographic_geometry_without_transform() -> None:
    resolution = CRSResolver().resolve(
        source_srid=4490,
        target_srid=4490,
        operation="dwithin",
        distance=2,
        distance_unit="km",
    )
    assert resolution.allowed is False
