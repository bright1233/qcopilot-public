"""Import the company geology dictionary into the structured query catalog.

Usage:
    python scripts/import_dictionary.py
    python scripts/import_dictionary.py --source D:/.../找矿字典带类型.md
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# When invoked as ``python scripts/import_dictionary.py`` Python puts
# only the scripts directory on sys.path.  Insert this backend root explicitly
# so a globally configured PYTHONPATH (for example another local project) can
# never shadow QCopilot's ``app`` package.
BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.config import settings  # noqa: E402
from app.data_query.domain_catalog import (  # noqa: E402
    DomainDictionaryRepository,
    parse_company_dictionary,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--source",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "data" / "找矿字典带类型.md",
    )
    parser.add_argument("--database-url", default=settings.stage4_database_url)
    args = parser.parse_args()
    source = args.source.resolve()
    dictionary = parse_company_dictionary(source)
    repository = DomainDictionaryRepository(args.database_url, source)
    repository.import_source()
    print(
        {
            "source": str(source),
            "source_version": dictionary.source_version,
            "table_count": len(dictionary.tables),
            "field_count": dictionary.field_count,
            "question_count": dictionary.question_count,
        }
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
