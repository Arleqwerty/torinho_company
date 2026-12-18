import os
import subprocess
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Genera un respaldo comprimido (pg_dump) de la base de datos PostgreSQL de TORINHO."

    def handle(self, *args, **options):
        db = settings.DATABASES["default"]
        if "postgresql" not in db["ENGINE"]:
            self.stderr.write("Este comando requiere PostgreSQL configurado.")
            return

        backups_dir = Path(settings.BASE_DIR) / "backups"
        backups_dir.mkdir(exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        outfile = backups_dir / f"torinho_{stamp}.dump"

        pg_dump = r"C:\Program Files\PostgreSQL\19\bin\pg_dump.exe"
        if not Path(pg_dump).exists():
            pg_dump = "pg_dump"

        env = os.environ.copy()
        env["PGPASSWORD"] = str(db.get("PASSWORD", ""))
        cmd = [
            pg_dump,
            "-h",
            str(db.get("HOST", "127.0.0.1")),
            "-p",
            str(db.get("PORT", "5432")),
            "-U",
            str(db.get("USER", "postgres")),
            "-F",
            "c",
            "-f",
            str(outfile),
            str(db["NAME"]),
        ]
        subprocess.run(cmd, env=env, check=True)
        self.stdout.write(self.style.SUCCESS(f"Respaldo generado en: {outfile}"))
