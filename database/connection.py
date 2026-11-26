
import os

import psycopg
from dotenv import load_dotenv

# Загружаем настройки из .env
load_dotenv()


def get_connection():
    """Создаёт подключение к базе данных ELIO."""

    return psycopg.connect(
        host=os.getenv("DB_HOST"),
        port=os.getenv("DB_PORT"),
        dbname=os.getenv("DB_NAME"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD")
    )


def test_connection():
    """Проверяет подключение к PostgreSQL."""

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT version(), current_database()")
                version, database = cursor.fetchone()

                print("Подключение к PostgreSQL успешно!")
                print(f"База данных: {database}")
                print(f"Версия: {version}")

    except Exception:
        # Connection diagnostics may include host/user details; keep this checker safe to share.
        print("Не удалось подключиться к PostgreSQL. Проверьте настройки подключения.")


if __name__ == "__main__":
    test_connection()
