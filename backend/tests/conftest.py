"""Keep pytest isolated from the operator's production runtime settings.

Real PostgreSQL/Celery acceptance is executed by the Stage scripts.  The
ordinary test suite must remain deterministic and must not assert against the
currently selected production project or mutate its data.
"""

import os

for _key, _value in {
    "QCOPILOT_REPOSITORY": "memory",
    "QCOPILOT_WORKFLOW_PERSISTENCE": "memory",
    "QCOPILOT_WORKFLOW_EXECUTOR": "local",
    "LANGGRAPH_CHECKPOINTER": "memory",
    "QCOPILOT_LLM_MODE": "mock",
    "LLM_FALLBACK_ENABLED": "true",
    "QCOPILOT_AUTH_REQUIRED": "false",
    "QCOPILOT_AUTH_SECRET": "",
    "QCOPILOT_CAPABILITY_TOKEN": "",
}.items():
    # Tests must override inherited machine/user environment values. Using
    # setdefault allowed a production capability token to leak into ordinary
    # tests and made the result depend on the developer workstation.
    os.environ[_key] = _value
