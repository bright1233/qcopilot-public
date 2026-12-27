import pytest

from app.workflow.adapters import GDALAdapter, GISDependencyUnavailable, QGISProcessingAdapter
from app.workflow.worker import CeleryWorkflowExecutor, WorkerUnavailable


def test_optional_gdal_and_qgis_adapters_fail_closed_without_runtime() -> None:
    gdal = GDALAdapter()
    qgis = QGISProcessingAdapter()
    if not gdal.available:
        with pytest.raises(GISDependencyUnavailable):
            gdal.require()
    if not qgis.available:
        with pytest.raises(GISDependencyUnavailable):
            qgis.initialize()


def test_celery_executor_does_not_fallback_to_shell_or_local_path() -> None:
    executor = CeleryWorkflowExecutor()
    if not executor.available:
        with pytest.raises(WorkerUnavailable):
            executor.enqueue_node(
                workflow_run_id="r", node_id="n", tool_name="vector.buffer", payload={}
            )
