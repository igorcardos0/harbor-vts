"""Write the API's OpenAPI document to packages/contracts/openapi.json.

    make openapi

The web app generates its TypeScript types from that file, and a test fails when the committed
copy no longer matches the code, so the two cannot drift apart silently.
"""

import json
from pathlib import Path

from harbor_api.app import create_app
from harbor_common.settings import Settings

TARGET = Path(__file__).resolve().parents[3] / "packages" / "contracts" / "openapi.json"


def build() -> str:
    # No database or Kafka is contacted: the engine is lazy and the feed is off.
    app = create_app(Settings(_env_file=None), start_feed=False)  # type: ignore[call-arg]
    return json.dumps(app.openapi(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    TARGET.write_text(build(), encoding="utf-8")
    print(f"wrote {TARGET}")
