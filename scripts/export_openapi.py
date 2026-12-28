"""Generate the API OpenAPI 3.1 draft artefact from the FastAPI app."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.api.app import create_app  # noqa: E402
from rag.config import Settings  # noqa: E402


def main() -> None:
    app = create_app(Settings())
    schema = app.openapi()
    target = Path("docs/api/openapi-3.1-draft.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {target} ({len(schema.get('paths', {}))} paths)")


if __name__ == "__main__":
    main()
