"""Install the reviewed sanitized schema into an empty, isolated demo database."""
import argparse
import os
from pathlib import Path
import sys

import psycopg
from database.connection import get_connection

ALLOWED_DATABASES = frozenset({"elio_demo", "elio_github_setup_test"})
ROOT = Path(__file__).resolve().parents[1]
SQL_FILES = (
    "database/setup/001_schema.sql", "database/setup/002_constraints_and_indexes.sql",
    "database/setup/003_views.sql", "database/setup/004_demo_data.sql",
    "database/setup/005_demo_accounts.sql", "database/educational/001_student_demo_table.sql",
    "database/educational/002_functions.sql", "database/educational/003_procedures.sql",
)


def install(database, connection_factory=get_connection):
    if database not in ALLOWED_DATABASES:
        raise ValueError("Разрешены только elio_demo и elio_github_setup_test")
    # Override before calling the existing connection factory; never probe the configured working DB.
    previous = os.environ.get("DB_NAME")
    os.environ["DB_NAME"] = database
    try:
        with connection_factory() as connection:
            actual = connection.execute("SELECT current_database()").fetchone()[0]
            if actual != database or actual not in ALLOWED_DATABASES:
                raise ValueError("Неверная целевая база; установка остановлена")
            print("Проверена целевая база:", actual)
            # Lock two concurrent installers without introducing any permanent database object.
            connection.execute("SELECT pg_advisory_xact_lock(%s)", (843092115,))
            occupied = connection.execute("""SELECT EXISTS (
                SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg_%'
                UNION ALL SELECT FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
                WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg_%'
                UNION ALL SELECT FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace
                WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg_%'
                )""").fetchone()[0]
            if occupied:
                raise ValueError("База не пуста. Существующие объекты не удаляются; используйте новую базу")
            for name in SQL_FILES:
                connection.execute((ROOT / name).read_text(encoding="utf-8"))
                print("Применён:", name)
        # Commit occurs only after every file succeeds; exceptions roll back the entire setup.
    finally:
        if previous is None:
            os.environ.pop("DB_NAME", None)
        else:
            os.environ["DB_NAME"] = previous


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", choices=sorted(ALLOWED_DATABASES), default="elio_demo")
    args = parser.parse_args()
    try:
        install(args.database)
    except (ValueError, psycopg.Error, OSError) as error:
        print(str(error) if isinstance(error, ValueError) else "Установка не выполнена; транзакция отменена. Проверьте локальное подключение и права.", file=sys.stderr)
        return 1
    print("Изолированная демонстрационная база подготовлена. Не используйте её для реальных данных.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
