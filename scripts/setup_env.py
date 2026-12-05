"""Create a local .env with independent random secrets, without printing them."""

import secrets
from pathlib import Path

root = Path(__file__).resolve().parents[1]
target = root / ".env"
if target.exists():
    raise SystemExit(".env already exists; refusing to overwrite")
db_password = secrets.token_hex(24)
app_password = secrets.token_hex(24)
redis_password = secrets.token_hex(24)
values = {
    "POSTGRES_DB": "campus",
    "POSTGRES_USER": "campus_migrate",
    "POSTGRES_PASSWORD": db_password,
    "APP_DB_PASSWORD": app_password,
    "REDIS_PASSWORD": redis_password,
    "SECRET_KEY": secrets.token_hex(32),
    "AI_ENCRYPTION_KEY": secrets.token_hex(32),
    "PAYMENT_PROVIDER": "disabled",
    "PAYMENT_WEBHOOK_SECRET": secrets.token_hex(32),
    "ENVIRONMENT": "development",
    "SITE_NAME": "Campus AI Library",
    "PUBLIC_ORIGIN": "http://localhost:3000",
    "COOKIE_SECURE": "false",
    "SESSION_HOURS": "24",
    "REGISTRATION_ENABLED": "true",
    "DATABASE_URL": f"postgresql+psycopg://campus_migrate:{db_password}@localhost:5432/campus",
    "REDIS_URL": f"redis://:{redis_password}@localhost:6379/0",
    "API_INTERNAL_URL": "http://127.0.0.1:8000",
    "MINIO_ROOT_USER": "campus-storage-owner",
    "MINIO_ROOT_PASSWORD": secrets.token_hex(24),
    "S3_ACCESS_KEY": "campus-storage",
    "S3_SECRET_KEY": secrets.token_hex(24),
    "S3_BUCKET": "campus-library",
    "S3_REGION": "us-east-1",
    "S3_ENDPOINT": "http://localhost:9000",
    "UPLOAD_MAX_BYTES": "104857600",
    "PROCESSING_TIMEOUT_SECONDS": "300",
    "OCR_LANGUAGES": "chi_sim+eng",
}
with target.open("x", encoding="utf-8", newline="\n") as output:
    output.write("# Local configuration. Never commit or share this file.\n")
    output.write("\n".join(f"{key}={value}" for key, value in values.items()) + "\n")
try:
    target.chmod(0o600)
except OSError:
    pass  # On Windows use the user's inherited directory ACL.
print("Created .env. Secret values were not printed.")
