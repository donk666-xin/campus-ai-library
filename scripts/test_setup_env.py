import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class SetupEnvTests(unittest.TestCase):
    def test_clean_install_generates_separate_secrets_without_overwriting(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scripts = root / "scripts"
            scripts.mkdir()
            generator = scripts / "setup_env.py"
            shutil.copyfile(Path(__file__).with_name("setup_env.py"), generator)
            template = Path(__file__).resolve().parents[1] / ".env.example"
            shutil.copyfile(template, root / ".env.example")

            first = subprocess.run(
                [sys.executable, str(generator)],
                capture_output=True,
                text=True,
                check=True,
            )
            config = root / ".env"
            original = config.read_text(encoding="utf-8")
            values = dict(
                line.split("=", 1) for line in original.splitlines() if "=" in line
            )
            credentials = [
                values[name]
                for name in (
                    "POSTGRES_PASSWORD",
                    "APP_DB_PASSWORD",
                    "REDIS_PASSWORD",
                    "SECRET_KEY",
                    "AI_ENCRYPTION_KEY",
                    "MINIO_ROOT_PASSWORD",
                    "S3_SECRET_KEY",
                )
            ]
            self.assertEqual(len(set(credentials)), len(credentials))
            for credential in credentials:
                self.assertRegex(credential, r"^[0-9a-f]{48,64}$")
                self.assertNotIn(credential, first.stdout + first.stderr)
            self.assertEqual(values["PAYMENT_PROVIDER"], "disabled")

            second = subprocess.run(
                [sys.executable, str(generator)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(second.returncode, 0)
            self.assertEqual(config.read_text(encoding="utf-8"), original)
