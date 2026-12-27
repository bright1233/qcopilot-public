"""Small runtime compatibility shim for the bundled QGIS Python 3.9 runtime.

The application targets Python 3.11+, while QGIS 3.22 ships Python 3.9.
Keeping this compatibility shim at the backend root lets the isolated QGIS
worker import the shared task contracts without changing the application
runtime on supported Python versions.
"""

import datetime  # noqa: I001


if not hasattr(datetime, "UTC"):
    setattr(datetime, "UTC", datetime.timezone.utc)  # noqa: B010, UP017
