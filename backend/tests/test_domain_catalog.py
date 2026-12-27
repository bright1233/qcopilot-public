from pathlib import Path

from app.data_query.domain_catalog import parse_company_dictionary


def test_company_dictionary_parser_extracts_tables_fields_and_questions() -> None:
    source = Path(__file__).parents[2] / "data" / "找矿字典带类型.md"
    dictionary = parse_company_dictionary(source)

    assert len(dictionary.tables) >= 200
    assert dictionary.field_count >= 3000
    assert dictionary.question_count >= 200
    first = next(
        item
        for item in dictionary.tables
        if item.physical_table == "geo_mineral_deposit_pnt"
    )
    assert first.table_id == "7505"
    assert "哪里有矿" in first.user_questions
    field = next(item for item in first.fields if item.physical_field == "kcc")
    assert field.name == "矿(床)点矿种类型"
    assert "矿种" in field.aliases


def test_company_dictionary_version_is_stable_for_same_source() -> None:
    source = Path(__file__).parents[2] / "data" / "找矿字典带类型.md"
    first = parse_company_dictionary(source)
    second = parse_company_dictionary(source)
    assert first.source_version == second.source_version
    assert first.source_version
