"""Regenerate the committed schema: python -m dpcommon.ingest"""

import json
from pathlib import Path

from . import SCHEMA_FILE, generate_schema

path = Path(__file__).with_name(SCHEMA_FILE)
path.write_text(json.dumps(generate_schema(), indent=2, sort_keys=True) + "\n")
print(f"wrote {path}")
