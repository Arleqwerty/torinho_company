import os
import sys
from pathlib import Path
import psycopg
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

db_name = os.getenv("DB_NAME", "torinho")
db_user = os.getenv("DB_USER", "postgres")
db_password = os.getenv("DB_PASSWORD", "postgres")
db_host = os.getenv("DB_HOST", "127.0.0.1")
db_port = os.getenv("DB_PORT", "5432")

try:
    conn = psycopg.connect(
        dbname="postgres",
        user=db_user,
        password=db_password,
        host=db_host,
        port=db_port,
        autocommit=True,
    )
except psycopg.OperationalError as exc:
    print(f"PG_AUTH_ERROR: {exc}", file=sys.stderr)
    sys.exit(2)

with conn.cursor() as cur:
    cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db_name,))
    if cur.fetchone():
        print(f"Base de datos '{db_name}' ya existe.")
    else:
        cur.execute(f'CREATE DATABASE "{db_name}"')
        print(f"Base de datos '{db_name}' creada en PostgreSQL.")
conn.close()
