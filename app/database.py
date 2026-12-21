import os
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol


DEFAULT_SQLITE_PATH = Path(__file__).resolve().parents[1] / "data" / "catalog.sqlite3"
Row = sqlite3.Row | Mapping[str, Any]


class Cursor(Protocol):
    def fetchone(self) -> Row | None: ...
    def fetchall(self) -> list[Row]: ...


class Connection(Protocol):
    def execute(self, query: str, params: tuple[str | int, ...] = (), /) -> Cursor: ...


@dataclass(frozen=True)
class SQLiteConnection:
    connection: sqlite3.Connection

    def execute(self, query: str, params: tuple[str | int, ...] = (), /) -> sqlite3.Cursor:
        # SQLite treats the shared SQL placeholders $1, $2 as named parameters.
        bindings = {str(index): value for index, value in enumerate(params, start=1)}
        return self.connection.execute(query, bindings)


@dataclass(frozen=True)
class Database:
    sqlite_path: Path = DEFAULT_SQLITE_PATH
    postgres_url: str | None = None

    @classmethod
    def from_env(cls) -> "Database":
        sqlite_path = Path(os.environ.get("VIDEO_PLATFORM_SQLITE_PATH", DEFAULT_SQLITE_PATH))
        postgres_url = os.environ.get("VIDEO_PLATFORM_DATABASE_URL") or None
        return cls(sqlite_path=sqlite_path, postgres_url=postgres_url)

    @contextmanager
    def session(self) -> Iterator[Connection]:
        if self.postgres_url:
            try:
                import psycopg
                from psycopg.rows import dict_row
            except ImportError as error:
                raise RuntimeError("Install requirements-postgres.txt to use PostgreSQL") from error

            with psycopg.connect(
                self.postgres_url,
                cursor_factory=psycopg.RawCursor,
                row_factory=dict_row,
                connect_timeout=5,
            ) as connection:
                yield connection
            return

        self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.sqlite_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            with connection:
                yield SQLiteConnection(connection)
