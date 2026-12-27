from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class CRSResolution(BaseModel):
    allowed: bool
    source_srid: int
    target_srid: int
    transform_required: bool
    distance_meters: float | None = None
    reason: str


class CRSResolver:
    """Resolve the CRS and distance unit before a spatial SQL builder runs."""

    def resolve(
        self,
        *,
        source_srid: int,
        target_srid: int | None = None,
        operation: Literal["intersects", "within", "contains", "dwithin", "bbox", "nearest"],
        distance: float | None = None,
        distance_unit: Literal["m", "km"] | None = None,
    ) -> CRSResolution:
        use_metric_target = operation == "dwithin" and source_srid in {4326, 4490}
        default_target = 3857 if use_metric_target else source_srid
        target = target_srid or default_target
        transform_required = target != source_srid
        if operation != "dwithin":
            return CRSResolution(
                allowed=True,
                source_srid=source_srid,
                target_srid=target,
                transform_required=transform_required,
                reason="空间关系不需要距离单位换算",
            )
        if distance is None or not distance_unit:
            return CRSResolution(
                allowed=False,
                source_srid=source_srid,
                target_srid=target,
                transform_required=transform_required,
                reason="dwithin 必须同时提供距离和单位",
            )
        distance_meters = distance * 1000 if distance_unit == "km" else distance
        if source_srid in {4326, 4490} and target == source_srid:
            return CRSResolution(
                allowed=False,
                source_srid=source_srid,
                target_srid=target,
                transform_required=False,
                distance_meters=distance_meters,
                reason="经纬度 geometry 不能直接使用米或公里做距离运算",
            )
        return CRSResolution(
            allowed=True,
            source_srid=source_srid,
            target_srid=target,
            transform_required=transform_required,
            distance_meters=distance_meters,
            reason="距离已统一为米，并在必要时转换到目标 CRS",
        )
