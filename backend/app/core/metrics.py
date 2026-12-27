"""Small dependency-free Prometheus exposition registry."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from threading import Lock


def _labels(values: Mapping[str, str] | None) -> tuple[tuple[str, str], ...]:
    return tuple(sorted((str(key), str(value)) for key, value in (values or {}).items()))


class MetricsRegistry:
    def __init__(self) -> None:
        self._lock = Lock()
        self._counters: defaultdict[
            tuple[str, tuple[tuple[str, str], ...]], float
        ] = defaultdict(float)
        self._observations: defaultdict[
            tuple[str, tuple[tuple[str, str], ...]], list[float]
        ] = defaultdict(list)

    def inc(self, name: str, value: float = 1, *, labels: Mapping[str, str] | None = None) -> None:
        with self._lock:
            self._counters[(name, _labels(labels))] += value

    def observe(
        self, name: str, value: float, *, labels: Mapping[str, str] | None = None
    ) -> None:
        with self._lock:
            values = self._observations[(name, _labels(labels))]
            values.append(float(value))
            if len(values) > 2000:
                del values[: len(values) - 2000]

    def render_prometheus(self) -> str:
        with self._lock:
            counters = list(self._counters.items())
            observations = [(key, list(values)) for key, values in self._observations.items()]
        lines: list[str] = []
        for (name, label_set), value in sorted(counters):
            lines.append(f"{name}{self._format_labels(label_set)} {value:g}")
        for (name, label_set), values in sorted(observations):
            if not values:
                continue
            labels = self._format_labels(label_set)
            ordered = sorted(values)
            p50 = ordered[int((len(ordered) - 1) * 0.50)]
            p95 = ordered[int((len(ordered) - 1) * 0.95)]
            lines.append(f"{name}_count{labels} {len(values)}")
            lines.append(f"{name}_sum{labels} {sum(values):g}")
            lines.append(f"{name}_max{labels} {max(values):g}")
            lines.append(f"{name}_p50{labels} {p50:g}")
            lines.append(f"{name}_p95{labels} {p95:g}")
        return "\n".join(lines) + ("\n" if lines else "")

    @staticmethod
    def _format_labels(label_set: tuple[tuple[str, str], ...]) -> str:
        if not label_set:
            return ""
        escaped = []
        for key, value in label_set:
            safe_value = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
            escaped.append(f'{key}="{safe_value}"')
        return "{" + ",".join(escaped) + "}"


metrics_registry = MetricsRegistry()


__all__ = ["MetricsRegistry", "metrics_registry"]
