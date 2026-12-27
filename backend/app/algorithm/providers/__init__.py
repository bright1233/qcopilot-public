"""Algorithm provider discovery and execution metadata.

Providers are deliberately separated from the durable algorithm catalog.  A
catalog item points at a trusted workflow handler, while a provider describes
where that handler originates (Python, QGIS, GDAL, GRASS, ...).
"""

from .base import AlgorithmProvider, ProviderAlgorithm, ProviderCapability
from .qgis import QGISProcessProvider
from .registry import provider_registry

__all__ = [
    "AlgorithmProvider",
    "ProviderAlgorithm",
    "ProviderCapability",
    "QGISProcessProvider",
    "provider_registry",
]
