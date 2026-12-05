"""Add a dedicated encryption master key without exposing or replacing an existing key."""

import re
import secrets
from pathlib import Path

target = Path(__file__).resolve().parents[1] / ".env"
if not target.exists():
    raise SystemExit("Run setup_env.py first")
value = target.read_text(encoding="utf-8")
pattern = r"(?m)^AI_ENCRYPTION_KEY=(.*)$"
matches = re.findall(pattern, value)
if len(matches) > 1 or any(item.strip().strip("\"'") for item in matches):
    raise SystemExit("Existing AI_ENCRYPTION_KEY found; refusing to replace it")
line = "AI_ENCRYPTION_KEY=" + secrets.token_hex(32)
value = re.sub(pattern, line, value) if matches else value.rstrip() + "\n" + line + "\n"
target.write_text(value, encoding="utf-8", newline="\n")
print("Configured a new encryption key. Back up .env securely; key was not printed.")
