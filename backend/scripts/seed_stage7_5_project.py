"""Seed the repeatable Stage 7.5 de-identified production project.

The seed writes only controlled, project-scoped records.  Report E2E still
has to resolve data through Stage 4, evidence through Stage 5, and derived
artifacts through the real Workflow runtime.

Usage:
    python scripts/seed_stage7_5_project.py seed
    python scripts/seed_stage7_5_project.py clean
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.models import (  # noqa: E402
    DataAsset,
    DataSource,
    KnowledgeBase,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgePipelineRun,
    KnowledgeVersion,
    Layer,
    Project,
    ProjectMember,
    Workflow,
    WorkflowArtifact,
    WorkflowEvent,
    WorkflowNodeRun,
    WorkflowRun,
    WorkflowVersion,
)
from app.db.session import build_engine  # noqa: E402
from app.rag.ingestion.pipeline import KnowledgeIngestionPipeline  # noqa: E402
from app.rag.storage import LocalFileStorage  # noqa: E402
from app.services.data_asset_storage import DataAssetStorage  # noqa: E402
from app.workflow.artifacts import ArtifactStore  # noqa: E402
from app.workflow.persistence import WorkflowPersistence  # noqa: E402
from app.workflow.schemas import WorkflowDefinition, WorkflowNode  # noqa: E402

PROJECT_A = "project_001"
PROJECT_B = "project_002"
KB_A = "kb_stage75_project_a"
KB_B = "kb_stage75_project_b"
SEED_WORKFLOW = "stage75_seed_inputs"
SEED_RUN = "stage75_seed_inputs_run"
ARTIFACT_ROOT = Path(
    os.environ.get(
        "QCOPILOT_ARTIFACT_ROOT",
        str(ROOT / "runtime" / "stage75" / "artifacts"),
    )
).resolve()
FILE_ROOT = Path(
    os.environ.get(
        "QCOPILOT_FILE_STORAGE_ROOT",
        str(ROOT / "runtime" / "stage75" / "files"),
    )
).resolve()


def _database_url() -> str:
    return os.environ.get(
        "DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/postgres"
    )


def _stage4_database_url() -> str:
    return os.environ.get(
        "STAGE4_DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/postgres"
    )


def _now() -> datetime:
    return datetime.now(UTC)


def _project_payloads() -> list[dict[str, Any]]:
    return [
        {
            "id": PROJECT_A,
            "name": "脱敏边坡稳定性示范项目 A",
            "description": "脱敏近真实地矿项目，用于 Stage 7.5 生产链验收。",
            "metadata": {
                "location": "中国东部某金矿区（脱敏）",
                "crs": "EPSG:3857",
                "area_km2": 12.5,
                "bbox": [13358338.0, 4420000.0, 13380000.0, 4442000.0],
                "project_stage": "详查",
                "source_matrix_version": "stage7.5-v1",
            },
        },
        {
            "id": PROJECT_B,
            "name": "脱敏隐蔽致灾因素示范项目 B",
            "description": "第二个脱敏项目，仅用于跨项目权限回归。",
            "metadata": {
                "location": "中国西部某试验区（脱敏）",
                "crs": "EPSG:3857",
                "area_km2": 8.4,
                "bbox": [12300000.0, 4100000.0, 12318000.0, 4118000.0],
                "project_stage": "普查",
                "source_matrix_version": "stage7.5-v1",
            },
        },
    ]


def _seed_database() -> tuple[sessionmaker, dict[str, Any]]:
    engine = build_engine(_database_url())
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    now = _now()
    projects = _project_payloads()
    with factory() as session:
        for payload in projects:
            project = session.get(Project, payload["id"])
            if project is None:
                project = Project(
                    id=payload["id"],
                    name=payload["name"],
                    description=payload["description"],
                    status="active",
                    updated_at=now,
                    metadata_json=payload["metadata"],
                )
                session.add(project)
            else:
                project.name = payload["name"]
                project.description = payload["description"]
                project.status = "active"
                project.updated_at = now
                project.metadata_json = payload["metadata"]

        session.execute(
            delete(ProjectMember).where(
                ProjectMember.user_id.in_(["stage75-user-a", "stage75-user-b"])
            )
        )
        source = session.get(DataSource, "stage75_postgis")
        if source is None:
            source = DataSource(id="stage75_postgis", created_at=now)
            session.add(source)
        source.name = "Stage 7.5 脱敏 PostGIS 数据源"
        source.source_type = "postgresql_postgis"
        source.connection_ref = "stage4_postgres"
        source.status = "active"
        source.read_only = True
        source.project_scope_json = [PROJECT_A]
        source.updated_at = now
        session.add_all(
            [
                ProjectMember(
                    project_id=PROJECT_A, user_id="stage75-user-a", role="owner"
                ),
                ProjectMember(
                    project_id=PROJECT_B, user_id="stage75-user-b", role="owner"
                ),
            ]
        )

        session.execute(
            delete(Layer).where(
                Layer.id.in_(["stage75_faults", "stage75_au_anomaly", "stage75_dem"])
            )
        )
        session.execute(
            delete(DataAsset).where(
                DataAsset.id.in_(["stage75_faults_asset", "stage75_dem_asset"])
            )
        )
        session.add_all(
            [
                Layer(
                    id="stage75_faults",
                    project_id=PROJECT_A,
                    name="脱敏断裂线",
                    layer_type="vector",
                    visible=True,
                    metadata_json={
                        "crs": "EPSG:3857",
                        "geometry_type": "LineString",
                        "table": "stage75_faults",
                        "data_source_id": "stage75_postgis",
                        "source": "stage75_seed_workflow_input",
                    },
                ),
                Layer(
                    id="stage75_dem",
                    project_id=PROJECT_A,
                    name="脱敏 DEM",
                    layer_type="raster",
                    visible=True,
                    metadata_json={
                        "crs": "EPSG:3857",
                        "asset_id": "stage75_dem_asset",
                        "source": "stage75_seed_workflow_input",
                    },
                ),
                Layer(
                    id="stage75_au_anomaly",
                    project_id=PROJECT_A,
                    name="脱敏 Au 异常面",
                    layer_type="vector",
                    visible=True,
                    metadata_json={
                        "crs": "EPSG:3857",
                        "geometry_type": "Polygon",
                        "table": "stage75_au_anomaly",
                        "data_source_id": "stage75_postgis",
                        "source": "stage75_seed_workflow_input",
                    },
                ),
                DataAsset(
                    id="stage75_faults_asset",
                    name="脱敏断裂线数据",
                    asset_type="vector",
                    source="workflow://stage75_seed_inputs/faults",
                    project_id=PROJECT_A,
                    status="published",
                    metadata_json={
                        "filename": "stage75_faults.geojson",
                        "content_type": "application/geo+json",
                    },
                    updated_at=now,
                ),
                DataAsset(
                    id="stage75_dem_asset",
                    name="脱敏 DEM 数据",
                    asset_type="raster",
                    source="workflow://stage75_seed_inputs/dem",
                    project_id=PROJECT_A,
                    status="published",
                    metadata_json={"filename": "stage75_dem.tif", "content_type": "image/tiff"},
                    updated_at=now,
                ),
            ]
        )
        session.commit()
    return factory, {item["id"]: item for item in projects}


def _clean_knowledge(factory: sessionmaker) -> None:
    with factory() as session:
        kb_ids = [KB_A, KB_B]
        session.execute(delete(KnowledgeChunk).where(KnowledgeChunk.knowledge_base_id.in_(kb_ids)))
        session.execute(
            delete(KnowledgePipelineRun).where(
                KnowledgePipelineRun.knowledge_base_id.in_(kb_ids)
            )
        )
        session.execute(
            delete(KnowledgeDocument).where(KnowledgeDocument.knowledge_base_id.in_(kb_ids))
        )
        session.execute(
            delete(KnowledgeVersion).where(KnowledgeVersion.knowledge_base_id.in_(kb_ids))
        )
        session.execute(delete(KnowledgeBase).where(KnowledgeBase.id.in_(kb_ids)))
        session.commit()


def _seed_knowledge(factory: sessionmaker) -> dict[str, Any]:
    _clean_knowledge(factory)
    now = _now()
    with factory() as session:
        session.add_all(
            [
                KnowledgeBase(
                    id=KB_A,
                    name="项目 A 地质与边坡知识库",
                    description="Stage 7.5 脱敏项目 A 的真实 Stage 5 索引。",
                    scope_type="project",
                    project_id=PROJECT_A,
                    status="draft",
                    created_at=now,
                    updated_at=now,
                ),
                KnowledgeBase(
                    id=KB_B,
                    name="项目 B 致灾因素知识库",
                    description="Stage 7.5 脱敏项目 B 的权限隔离索引。",
                    scope_type="project",
                    project_id=PROJECT_B,
                    status="draft",
                    created_at=now,
                    updated_at=now,
                ),
            ]
        )
        session.commit()

    storage = LocalFileStorage(FILE_ROOT)
    pipeline = KnowledgeIngestionPipeline(build_engine(_database_url()), storage)
    documents = {
        KB_A: [
            (
                "stage75_project_a_geology.md",
                "项目 A 地质背景（脱敏）",
                """# 地质背景

项目 A 位于脱敏金矿区，区域构造受 NE35° 方向断裂控制。

# 边坡工程地质

边坡岩体以中风化变质岩为主，节理面倾向与坡面组合关系是稳定性分析的重点。

# 稳定性资料要求

边坡稳定性评价应结合坡度、结构面、排水条件与现场监测资料，缺失资料应标记为待补充。
""",
            ),
            (
                "stage75_project_a_hazard.md",
                "项目 A 隐蔽致灾因素记录（脱敏）",
                """# 隐蔽致灾因素

已登记的致灾因素包括软弱夹层、局部卸荷裂隙和强降雨入渗。

# 处置建议

建议对高陡边坡设置分级巡查和排水维护，并以真实监测数据更新风险分区。
""",
            ),
        ],
        KB_B: [
            (
                "stage75_project_b_geology.md",
                "项目 B 地质背景（脱敏）",
                """# 项目 B 地质背景

项目 B 为独立脱敏试验区，资料仅属于项目 B。

# 权限验证内容

项目 B 文档不得被项目 A 的报告源解析器读取。
""",
            )
        ],
    }
    results: list[dict[str, Any]] = []

    async def ingest_all() -> None:
        for kb_id, items in documents.items():
            project_id = PROJECT_A if kb_id == KB_A else PROJECT_B
            for file_name, title, content in items:
                file_id = f"stage75_{project_id}_{Path(file_name).stem}"
                result = await pipeline.ingest(
                    knowledge_base_id=kb_id,
                    project_id=project_id,
                    file_id=file_id,
                    file_name=file_name,
                    mime_type="text/markdown",
                    content=content.encode("utf-8"),
                    title=title,
                    duplicate_policy="replace",
                )
                results.append(result.model_dump(mode="json"))

    asyncio.run(ingest_all())
    with factory() as session:
        bases = session.scalars(
            select(KnowledgeBase).where(KnowledgeBase.id.in_([KB_A, KB_B]))
        ).all()
        counts = {item.id: item.document_count for item in bases}
    return {"knowledge_bases": [KB_A, KB_B], "document_counts": counts, "ingestion": results}


def _geojson_bytes() -> bytes:
    return json.dumps(
        {
            "type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": "EPSG:3857"}},
            "features": [
                {
                    "type": "Feature",
                    "properties": {"fault_id": "F-A-01", "class": "regional"},
                    "geometry": {"type": "LineString", "coordinates": [[0, 0], [1800, 1800]]},
                },
                {
                    "type": "Feature",
                    "properties": {"fault_id": "F-A-02", "class": "local"},
                    "geometry": {"type": "LineString", "coordinates": [[0, 1800], [1800, 0]]},
                },
            ],
        },
        ensure_ascii=False,
    ).encode("utf-8")


def _dem_bytes() -> tuple[bytes, dict[str, Any]]:
    import numpy as np
    from rasterio.io import MemoryFile
    from rasterio.transform import from_origin

    array = np.linspace(100.0, 180.0, 64 * 64, dtype="float32").reshape((1, 64, 64))
    profile = {
        "driver": "GTiff",
        "height": 64,
        "width": 64,
        "count": 1,
        "dtype": "float32",
        "crs": "EPSG:3857",
        "transform": from_origin(0, 6400, 100, 100),
    }
    with MemoryFile() as memory:
        with memory.open(**profile) as dataset:
            dataset.write(array)
        return memory.read(), {
            "width": 64,
            "height": 64,
            "count": 1,
            "dtype": "float32",
            "crs": "EPSG:3857",
            "bbox": [0.0, 0.0, 6400.0, 6400.0],
        }


def _seed_workflow_inputs(factory: sessionmaker) -> dict[str, Any]:
    stage4_engine = create_engine(_stage4_database_url())
    with stage4_engine.begin() as connection:
        connection.execute(text("DROP TABLE IF EXISTS qcopilot_stage4.stage75_faults"))
        connection.execute(text("DROP TABLE IF EXISTS qcopilot_stage4.stage75_au_anomaly"))
        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS qcopilot_stage4.stage75_faults (
                    id integer PRIMARY KEY,
                    project_id varchar(64) NOT NULL,
                    fault_id varchar(64) NOT NULL,
                    class varchar(64) NOT NULL,
                    geom geometry(LineString, 3857) NOT NULL
                )
                """
            )
        )
        connection.execute(
            text("DELETE FROM qcopilot_stage4.stage75_faults WHERE project_id = :project_id"),
            {"project_id": PROJECT_A},
        )
        connection.execute(
            text(
                """
                INSERT INTO qcopilot_stage4.stage75_faults
                    (id, project_id, fault_id, class, geom)
                VALUES
                    (1, :project_id, 'F-A-01', 'regional',
                     ST_GeomFromText('LINESTRING(0 0, 1800 1800)', 3857)),
                    (2, :project_id, 'F-A-02', 'local',
                     ST_GeomFromText('LINESTRING(0 1800, 1800 0)', 3857))
                """
            ),
            {"project_id": PROJECT_A},
        )
        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS qcopilot_stage4.stage75_au_anomaly (
                    id integer PRIMARY KEY,
                    project_id varchar(64) NOT NULL,
                    anomaly_id varchar(64) NOT NULL,
                    grade double precision NOT NULL,
                    geom geometry(Polygon, 3857) NOT NULL
                )
                """
            )
        )
        connection.execute(
            text(
                "DELETE FROM qcopilot_stage4.stage75_au_anomaly WHERE project_id = :project_id"
            ),
            {"project_id": PROJECT_A},
        )
        connection.execute(
            text(
                """
                INSERT INTO qcopilot_stage4.stage75_au_anomaly
                    (id, project_id, anomaly_id, grade, geom)
                VALUES
                    (1, :project_id, 'AU-A-01', 1.8,
                     ST_GeomFromText(
                         'POLYGON((200 200, 1600 200, 1600 1600, 200 1600, 200 200))',
                         3857
                     ))
                """
            ),
            {"project_id": PROJECT_A},
        )
    stage4_engine.dispose()
    repository = WorkflowPersistence(_database_url())
    store = ArtifactStore(ARTIFACT_ROOT)
    workflow = WorkflowDefinition(
        workflow_id=SEED_WORKFLOW,
        project_id=PROJECT_A,
        name="Stage 7.5 真实工作流输入资料",
        description="受控脱敏项目输入 Artifact，不是报告输出 Fixture。",
        nodes=[WorkflowNode(id="seed_inputs", tool_name="vector.fix_geometries")],
        created_by="stage75-seed",
        source_type="manual",
    )
    with factory() as session:
        session.execute(
            delete(WorkflowEvent).where(WorkflowEvent.workflow_run_id == SEED_RUN)
        )
        session.execute(
            delete(WorkflowArtifact).where(WorkflowArtifact.workflow_run_id == SEED_RUN)
        )
        session.execute(delete(WorkflowNodeRun).where(WorkflowNodeRun.workflow_run_id == SEED_RUN))
        session.execute(delete(WorkflowRun).where(WorkflowRun.id == SEED_RUN))
        session.execute(delete(WorkflowVersion).where(WorkflowVersion.workflow_id == SEED_WORKFLOW))
        session.execute(delete(Workflow).where(Workflow.id == SEED_WORKFLOW))
        session.commit()
    repository.save_definition(workflow)
    repository.create_run(SEED_RUN, workflow, project_id=PROJECT_A)

    vector = store.put_bytes(
        _geojson_bytes(),
        project_id=PROJECT_A,
        workflow_run_id=SEED_RUN,
        node_run_id="seed_faults",
        artifact_type="vector",
        file_format="geojson",
        temporary=False,
        provenance={
            "workflow_id": SEED_WORKFLOW,
            "tool_name": "seed.vector_input",
            "tool_version": "stage75-v1",
            "project_id": PROJECT_A,
        },
    )
    raster_bytes, raster_meta = _dem_bytes()
    raster = store.put_bytes(
        raster_bytes,
        project_id=PROJECT_A,
        workflow_run_id=SEED_RUN,
        node_run_id="seed_dem",
        artifact_type="raster",
        file_format="tif",
        metadata=raster_meta,
        temporary=False,
        provenance={
            "workflow_id": SEED_WORKFLOW,
            "tool_name": "seed.raster_input",
            "tool_version": "stage75-v1",
            "project_id": PROJECT_A,
        },
    )
    asset_storage = DataAssetStorage()
    asset_storage.put_bytes(
        raster_bytes,
        asset_id="stage75_dem_asset",
        filename="stage75_dem.tif",
        content_type="image/tiff",
    )
    vector_node = repository.save_node_run(
        SEED_RUN,
        "seed_faults",
        "seed.vector_input",
        status="completed",
        output_json={"success": True, "outputs": {"output": vector.ref.model_dump()}},
        artifact_ids=[vector.ref.id],
        worker_name="stage75-seed",
    )
    raster_node = repository.save_node_run(
        SEED_RUN,
        "seed_dem",
        "seed.raster_input",
        status="completed",
        output_json={"success": True, "outputs": {"output": raster.ref.model_dump()}},
        artifact_ids=[raster.ref.id],
        worker_name="stage75-seed",
    )
    for stored, node_run_id, layer_id, metadata in [
        (
            vector,
            vector_node,
            "stage75_faults",
            {"feature_count": 2, "geometry_type": "LineString"},
        ),
        (raster, raster_node, "stage75_dem", raster_meta),
    ]:
        repository.save_artifact(
            {
                "id": stored.ref.id,
                "project_id": PROJECT_A,
                "workflow_run_id": SEED_RUN,
                "node_run_id": node_run_id,
                "artifact_type": stored.ref.artifact_type,
                "format": stored.ref.format,
                "storage_uri": stored.ref.storage_uri,
                "layer_id": layer_id,
                "crs": metadata.get("crs"),
                "geometry_type": metadata.get("geometry_type"),
                "bbox_json": metadata.get("bbox"),
                "size_bytes": stored.ref.metadata["size_bytes"],
                "checksum": stored.ref.metadata["checksum"],
                "metadata_json": {
                    **stored.ref.metadata,
                    **metadata,
                    "provenance": stored.provenance,
                },
                "temporary": False,
                "created_at": stored.created_at,
            }
        )
    repository.update_run(SEED_RUN, status="completed", progress=100, completed_at=_now())
    repository.record_event(SEED_RUN, "workflow.seed.completed", {"artifact_count": 2})
    return {
        "workflow_run_id": SEED_RUN,
        "vector_artifact_id": vector.ref.id,
        "raster_artifact_id": raster.ref.id,
        "artifact_root": str(ARTIFACT_ROOT),
    }


def seed() -> dict[str, Any]:
    factory, projects = _seed_database()
    knowledge = _seed_knowledge(factory)
    workflow = _seed_workflow_inputs(factory)
    source_matrix = {
        "project_metadata": PROJECT_A,
        "location_crs_area": f"project:{PROJECT_A}",
        "fault_count": "data.query:real",
        "slope_information": "project_metadata+data.query:real",
        "fault_description": f"rag.search:{KB_A}",
        "geology_background": f"rag.search:{KB_A}",
        "slope_map": "workflow_artifact:derived_raster",
        "overlay_analysis": "workflow_artifact:derived_vector",
        "statistics_table": "data.query:real",
        "historical_file": f"project_file:{PROJECT_A}",
    }
    output = {
        "status": "seeded",
        "projects": projects,
        "knowledge": knowledge,
        "workflow": workflow,
        "source_matrix": source_matrix,
        "file_root": str(FILE_ROOT),
    }
    evidence_path = ROOT / "runtime" / "stage75" / "seed" / "source-matrix.json"
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    evidence_path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    return output


def clean() -> dict[str, Any]:
    factory, _ = _seed_database()
    _clean_knowledge(factory)
    old_artifact_ids: list[str] = []
    with factory() as session:
        session.execute(delete(ProjectMember).where(ProjectMember.user_id.like("stage75-%")))
        session.execute(
            delete(Layer).where(
                Layer.id.in_(["stage75_faults", "stage75_au_anomaly", "stage75_dem"])
            )
        )
        session.execute(
            delete(DataAsset).where(
                DataAsset.id.in_(["stage75_faults_asset", "stage75_dem_asset"])
            )
        )
        session.execute(
            delete(WorkflowEvent).where(WorkflowEvent.workflow_run_id == SEED_RUN)
        )
        old_artifact_ids = list(
            session.scalars(
                select(WorkflowArtifact.id).where(
                    WorkflowArtifact.workflow_run_id == SEED_RUN
                )
            ).all()
        )
        session.execute(
            delete(WorkflowArtifact).where(WorkflowArtifact.workflow_run_id == SEED_RUN)
        )
        session.execute(delete(WorkflowNodeRun).where(WorkflowNodeRun.workflow_run_id == SEED_RUN))
        session.execute(delete(WorkflowRun).where(WorkflowRun.id == SEED_RUN))
        session.execute(delete(WorkflowVersion).where(WorkflowVersion.workflow_id == SEED_WORKFLOW))
        session.execute(delete(Workflow).where(Workflow.id == SEED_WORKFLOW))
        session.commit()
    for path in FILE_ROOT.glob("stage75_*"):
        path.unlink(missing_ok=True)
    for artifact_id in old_artifact_ids:
        for path in ARTIFACT_ROOT.glob(f"{artifact_id}.*"):
            path.unlink(missing_ok=True)
    return {"status": "cleaned", "projects_preserved": [PROJECT_A, PROJECT_B]}


parser = argparse.ArgumentParser()
parser.add_argument("command", choices=("seed", "clean"))
args = parser.parse_args()
print(json.dumps(seed() if args.command == "seed" else clean(), ensure_ascii=False, indent=2))
