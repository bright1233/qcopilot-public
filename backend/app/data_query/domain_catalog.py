"""Company-provided geology dictionary ingestion and lookup helpers.

The source document is deliberately parsed into a structured catalog instead
of being used only as a RAG document.  This gives the query planner stable
table/field names while preserving the original Chinese semantics and user
question examples for retrieval and audit.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import sessionmaker

from app.db.models import DataDictionaryField, DataDictionaryQuestion, DataDictionaryTable
from app.db.session import build_engine

_TABLE_RE = re.compile(r"^##\s*表：(?P<name>.+?)\s*\((?P<table>[^()]+)\)\s*$")
_ID_RE = re.compile(r"^\*\*表ID\*\*：(?P<value>.+?)\s*$")
_MODULE_RE = re.compile(r"^\*\*模块ID\*\*：(?P<value>.+?)\s*$")
_TYPE_RE = re.compile(r"^\*\*数据类型\*\*：(?P<value>.+?)\s*$")
_FIELD_RE = re.compile(r"^•\s*\*\*(?P<name>.+?)\*\*\s*\((?P<field>[^()]+)\)\s*$")


@dataclass(frozen=True)
class DictionaryFieldRecord:
    name: str
    physical_field: str
    semantic: str = ""
    aliases: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class DictionaryTableRecord:
    table_id: str
    module_id: str | None
    name: str
    physical_table: str
    data_types: list[str] = field(default_factory=list)
    semantics: list[str] = field(default_factory=list)
    user_questions: list[str] = field(default_factory=list)
    fields: list[DictionaryFieldRecord] = field(default_factory=list)


@dataclass(frozen=True)
class CompanyDictionary:
    source_path: str
    source_version: str
    tables: list[DictionaryTableRecord]

    @property
    def field_count(self) -> int:
        return sum(len(table.fields) for table in self.tables)

    @property
    def question_count(self) -> int:
        return sum(len(table.user_questions) for table in self.tables)


def _clean(value: str) -> str:
    return value.replace("\ufeff", "").strip()


def _items(lines: list[str]) -> list[str]:
    return [_clean(line.lstrip("•- ")) for line in lines if _clean(line)]


def parse_company_dictionary(path: str | Path) -> CompanyDictionary:
    """Parse ``找矿字典带类型.md`` without making assumptions about table order."""

    source = Path(path)
    raw = source.read_bytes()
    version = hashlib.sha256(raw).hexdigest()[:16]
    blocks = re.split(r"\n\s*-{5,}\s*\n", raw.decode("utf-8-sig", errors="replace"))
    tables: list[DictionaryTableRecord] = []

    for block in blocks:
        lines = [_clean(line) for line in block.splitlines()]
        header_index = next(
            (index for index, line in enumerate(lines) if _TABLE_RE.match(line)), None
        )
        if header_index is None:
            continue
        header = _TABLE_RE.match(lines[header_index])
        assert header is not None
        table_id = ""
        module_id: str | None = None
        data_types: list[str] = []
        semantics: list[str] = []
        questions: list[str] = []
        fields: list[DictionaryFieldRecord] = []
        section = "metadata"
        current_field: dict[str, Any] | None = None

        def flush_field() -> None:
            nonlocal current_field
            if current_field and current_field.get("physical_field"):
                fields.append(  # noqa: B023
                    DictionaryFieldRecord(
                        name=str(current_field.get("name", "")),
                        physical_field=str(current_field["physical_field"]),
                        semantic=str(current_field.get("semantic", "")),
                        aliases=list(current_field.get("aliases", [])),
                    )
                )
            current_field = None

        for line in lines[header_index + 1 :]:
            if not line:
                continue
            if line.startswith("**表ID**"):
                match = _ID_RE.match(line)
                if match:
                    table_id = _clean(match.group("value"))
                continue
            if line.startswith("**模块ID**"):
                match = _MODULE_RE.match(line)
                if match:
                    module_id = _clean(match.group("value"))
                continue
            if line.startswith("**数据类型**"):
                match = _TYPE_RE.match(line)
                if match:
                    data_types = [
                        item.strip()
                        for item in match.group("value").split("、")
                        if item.strip()
                    ]
                continue
            if line in {"【表语义】", "【用户问法】", "**字段列表**："}:
                flush_field()
                section = {
                    "【表语义】": "semantics",
                    "【用户问法】": "questions",
                    "**字段列表**：": "fields",
                }[line]
                continue
            field_match = _FIELD_RE.match(line)
            if field_match:
                flush_field()
                current_field = {
                    "name": _clean(field_match.group("name")),
                    "physical_field": _clean(field_match.group("field")),
                    "aliases": [],
                }
                continue
            if section == "fields" and current_field is not None:
                if line.startswith("语义："):
                    current_field["semantic"] = _clean(line.removeprefix("语义："))
                elif line.startswith("同义词："):
                    current_field["aliases"] = [
                        item.strip()
                        for item in line.removeprefix("同义词：").split("、")
                        if item.strip()
                    ]
                continue
            if section == "semantics":
                semantics.extend(_items([line]))
            elif section == "questions":
                questions.extend(_items([line]))
        flush_field()

        if not table_id:
            # Keep malformed source blocks out of the catalog rather than
            # inventing an identifier that could later collide with a real one.
            continue
        tables.append(
            DictionaryTableRecord(
                table_id=table_id,
                module_id=module_id,
                name=_clean(header.group("name")),
                physical_table=_clean(header.group("table")),
                data_types=data_types,
                semantics=semantics,
                user_questions=questions,
                fields=fields,
            )
        )

    return CompanyDictionary(str(source), version, tables)


def _stable_id(prefix: str, *values: str) -> str:
    raw = ":".join(values).encode("utf-8")
    return f"{prefix}_{hashlib.sha256(raw).hexdigest()[:32]}"


class DomainDictionaryRepository:
    """Persist and search the parsed company dictionary."""

    def __init__(self, database_url: str, source_path: str | Path) -> None:
        self.source_path = str(source_path)
        engine = build_engine(database_url)
        self.session_factory = sessionmaker(
            bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
        )

    def import_source(self, *, replace_version: bool = True) -> CompanyDictionary:
        dictionary = parse_company_dictionary(self.source_path)
        now = datetime.now(UTC)
        with self.session_factory() as session:
            if replace_version:
                table_ids = list(
                    session.scalars(
                        select(DataDictionaryTable.id).where(
                            DataDictionaryTable.source_version == dictionary.source_version
                        )
                    )
                )
                if table_ids:
                    session.execute(
                        delete(DataDictionaryQuestion).where(
                            DataDictionaryQuestion.table_ref.in_(table_ids)
                        )
                    )
                    session.execute(
                        delete(DataDictionaryField).where(DataDictionaryField.table_ref.in_(table_ids))
                    )
                    session.execute(
                        delete(DataDictionaryTable).where(DataDictionaryTable.id.in_(table_ids))
                    )
            table_refs: list[tuple[DictionaryTableRecord, str]] = []
            for table_index, table in enumerate(dictionary.tables):
                table_ref = _stable_id(
                    "dict_table",
                    dictionary.source_version,
                    str(table_index),
                    table.table_id,
                    table.physical_table,
                )
                table_refs.append((table, table_ref))
                session.add(
                    DataDictionaryTable(
                        id=table_ref,
                        source_version=dictionary.source_version,
                        table_id=table.table_id,
                        module_id=table.module_id,
                        table_name=table.name,
                        physical_table=table.physical_table,
                        data_types_json=table.data_types,
                        semantics_json=table.semantics,
                        user_questions_json=table.user_questions,
                        source_path=dictionary.source_path,
                        created_at=now,
                        updated_at=now,
                    )
                )
            # The models intentionally expose foreign-key IDs rather than
            # ORM relationships.  Flush the parent rows before inserting
            # fields/questions so PostgreSQL enforces the FK deterministically.
            session.flush()
            for table_index, (table, table_ref) in enumerate(table_refs):
                for field_index, field_record in enumerate(table.fields):
                    session.add(
                        DataDictionaryField(
                            id=_stable_id(
                                "dict_field",
                                dictionary.source_version,
                                str(table_index),
                                table.physical_table,
                                str(field_index),
                                field_record.physical_field,
                            ),
                            table_ref=table_ref,
                            field_name=field_record.name,
                            physical_field=field_record.physical_field,
                            semantic=field_record.semantic,
                            aliases_json=field_record.aliases,
                            created_at=now,
                            updated_at=now,
                        )
                    )
                for question_index, question in enumerate(table.user_questions):
                    session.add(
                        DataDictionaryQuestion(
                            id=_stable_id(
                                "dict_question",
                                dictionary.source_version,
                                str(table_index),
                                table.physical_table,
                                str(question_index),
                                question,
                            ),
                            table_ref=table_ref,
                            question=question,
                            created_at=now,
                        )
                    )
            session.commit()
        return dictionary

    def summary(self, source_version: str | None = None) -> dict[str, Any]:
        with self.session_factory() as session:
            query = select(DataDictionaryTable)
            if source_version:
                query = query.where(DataDictionaryTable.source_version == source_version)
            tables = list(session.scalars(query))
            table_ids = [item.id for item in tables]
            field_count = 0
            question_count = 0
            if table_ids:
                field_count = int(
                    session.scalar(
                        select(func.count()).select_from(DataDictionaryField).where(
                            DataDictionaryField.table_ref.in_(table_ids)
                        )
                    )
                    or 0
                )
                question_count = int(
                    session.scalar(
                        select(func.count()).select_from(DataDictionaryQuestion).where(
                            DataDictionaryQuestion.table_ref.in_(table_ids)
                        )
                    )
                    or 0
                )
            versions = sorted({item.source_version for item in tables})
            return {
                "source_versions": versions,
                "table_count": len(tables),
                "field_count": field_count,
                "question_count": question_count,
            }
