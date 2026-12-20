#!/usr/bin/env python3
"""Block any edit under generated/: the hook enforces what AGENTS.md used to say."""
import json
import sys

payload = json.load(sys.stdin)
path = payload.get("tool_input", {}).get("file_path", "")
if "/generated/" in path or path.startswith("generated/"):
    print("generated/ is produced by `make gen`; edit its source instead.", file=sys.stderr)
    sys.exit(2)
