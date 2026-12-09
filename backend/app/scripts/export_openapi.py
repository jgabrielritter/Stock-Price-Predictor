"""Write the OpenAPI document deterministically (used for frontend type generation and CI drift
checks). Builds the app with an empty configuration so local .env values never leak into it."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from app.core.config import Settings
from app.main import create_app


def main() -> None:
    settings = Settings(_env_file=None, log_level="WARNING", database_url=None)
    document = create_app(settings).openapi()
    output = json.dumps(document, indent=2, sort_keys=True) + "\n"
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(output, encoding="utf-8")
    else:
        sys.stdout.write(output)


if __name__ == "__main__":
    main()
