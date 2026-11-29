#!/usr/bin/env pytest

"""Tests for ``sqlite.fix.id.autoincrement.py``."""

import sqlite3
import sys

import pytest


@pytest.fixture
def fixer(load_script):
    return load_script("sqlite.fix.id.autoincrement.py")


def create_database(path, statements):
    """Execute *statements* against a new database at *path*."""
    conn = sqlite3.connect(path)
    try:
        for statement in statements:
            conn.execute(statement)
        conn.commit()
    finally:
        conn.close()
    return path


def table_names(path):
    """Return the table names stored in *path*."""
    conn = sqlite3.connect(path)
    try:
        return {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    finally:
        conn.close()


def rows(path, table="t", order_by="id"):
    """Return every row from *table* ordered by *order_by*."""
    conn = sqlite3.connect(path)
    try:
        return conn.execute(f"SELECT * FROM {table} ORDER BY {order_by}").fetchall()
    finally:
        conn.close()


def create_sql(path, table="t"):
    """Return the CREATE TABLE statement for *table*."""
    conn = sqlite3.connect(path)
    try:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        return row[0]
    finally:
        conn.close()


def test_fills_null_ids_from_max_plus_one_in_row_order(fixer, tmp_path):
    path = create_database(
        tmp_path / "nulls.db",
        [
            "CREATE TABLE t (id INTEGER, name TEXT)",
            "INSERT INTO t VALUES (1, 'one')",
            "INSERT INTO t VALUES (NULL, 'two')",
            "INSERT INTO t VALUES (5, 'five')",
            "INSERT INTO t VALUES (NULL, 'four')",
        ],
    )

    assert fixer.fix_table_ids(str(path), "t") is True

    assert rows(path) == [
        (1, "one"),
        (5, "five"),
        (6, "two"),
        (7, "four"),
    ]
    assert "AUTOINCREMENT" in create_sql(path)


def test_non_autoincrement_ids_without_nulls_are_kept(fixer, tmp_path):
    path = create_database(
        tmp_path / "existing.db",
        [
            "CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT)",
            "INSERT INTO t VALUES (1, 'one'), (2, 'two')",
        ],
    )

    assert fixer.fix_table_ids(str(path), "t") is True

    assert rows(path) == [(1, "one"), (2, "two")]
    assert "AUTOINCREMENT" in create_sql(path)


def test_running_twice_is_idempotent(fixer, tmp_path):
    path = create_database(
        tmp_path / "idempotent.db",
        [
            "CREATE TABLE t (id INTEGER, name TEXT)",
            "INSERT INTO t VALUES (NULL, 'one'), (NULL, 'two')",
        ],
    )

    assert fixer.fix_table_ids(str(path), "t") is True
    first = rows(path)
    assert fixer.fix_table_ids(str(path), "t") is True

    assert rows(path) == first
    assert first == [(1, "one"), (2, "two")]


def test_custom_id_column(fixer, tmp_path):
    path = create_database(
        tmp_path / "custom.db",
        [
            "CREATE TABLE users (user_id INTEGER, name TEXT)",
            "INSERT INTO users VALUES (NULL, 'one'), (NULL, 'two')",
        ],
    )

    assert fixer.fix_table_ids(str(path), "users", id_column="user_id") is True

    assert rows(path, table="users", order_by="user_id") == [
        (1, "one"),
        (2, "two"),
    ]
    assert "AUTOINCREMENT" in create_sql(path, table="users")


def test_missing_table_returns_false_and_prints_error(fixer, tmp_path, capsys):
    path = create_database(tmp_path / "missing.db", ["CREATE TABLE t (id INTEGER)"])

    assert fixer.fix_table_ids(str(path), "nope") is False

    captured = capsys.readouterr()
    assert "does not exist" in captured.out
    assert table_names(path) == {"t"}


def test_missing_id_column_returns_false_and_prints_error(fixer, tmp_path, capsys):
    path = create_database(
        tmp_path / "missing_column.db",
        ["CREATE TABLE t (other INTEGER, name TEXT)"],
    )

    assert fixer.fix_table_ids(str(path), "t") is False

    captured = capsys.readouterr()
    assert "Column 'id' does not exist" in captured.out
    assert table_names(path) == {"t"}


def test_empty_table_is_recreated_with_autoincrement(fixer, tmp_path):
    path = create_database(
        tmp_path / "empty.db",
        ["CREATE TABLE t (id INTEGER, name TEXT)"],
    )

    assert fixer.fix_table_ids(str(path), "t") is True

    assert rows(path) == []
    assert "AUTOINCREMENT" in create_sql(path)


def test_other_columns_not_null_defaults_and_values_are_preserved(fixer, tmp_path):
    path = create_database(
        tmp_path / "columns.db",
        [
            (
                "CREATE TABLE t ("
                "id INTEGER, "
                "name TEXT NOT NULL DEFAULT 'anonymous', "
                "score REAL DEFAULT 1.5, "
                "note TEXT"
                ")"
            ),
            "INSERT INTO t (id, name, score, note) VALUES (NULL, 'one', 9.5, 'x')",
            "INSERT INTO t (id, name, score) VALUES (NULL, 'two', NULL)",
        ],
    )

    assert fixer.fix_table_ids(str(path), "t") is True

    assert rows(path) == [
        (1, "one", 9.5, "x"),
        (2, "two", None, None),
    ]
    conn = sqlite3.connect(path)
    try:
        info = {row[1]: row for row in conn.execute("PRAGMA table_info(t)")}
    finally:
        conn.close()
    assert info["name"][2] == "TEXT"
    assert info["name"][3] == 1
    assert info["name"][4] == "'anonymous'"
    assert info["score"][2] == "REAL"
    assert info["score"][3] == 0
    assert info["score"][4] == "1.5"
    assert info["note"][4] is None

    conn = sqlite3.connect(path)
    try:
        conn.execute("INSERT INTO t (id) VALUES (3)")
        conn.commit()
        assert conn.execute("SELECT name, score FROM t WHERE id = 3").fetchone() == (
            "anonymous",
            1.5,
        )
    finally:
        conn.close()


def test_failure_partway_leaves_no_temp_table(fixer, tmp_path):
    path = create_database(
        tmp_path / "failure.db",
        [
            "CREATE TABLE t (id TEXT, name TEXT)",
            "INSERT INTO t VALUES ('not-an-integer', 'one')",
        ],
    )

    assert fixer.fix_table_ids(str(path), "t") is False

    assert "t_temp" not in table_names(path)
    assert rows(path, order_by="rowid") == [("not-an-integer", "one")]
    assert "AUTOINCREMENT" not in create_sql(path)


def test_main_missing_database_exits_with_error(fixer, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(sys, "argv", ["sqlite.fix.id.autoincrement.py", "gone.db", "t"])

    with pytest.raises(SystemExit) as excinfo:
        fixer.main()

    assert excinfo.value.code == 1
    assert "does not exist" in capsys.readouterr().err


def test_main_success_exits_zero(fixer, monkeypatch, tmp_path):
    path = create_database(
        tmp_path / "main.db",
        [
            "CREATE TABLE t (id INTEGER, name TEXT)",
            "INSERT INTO t VALUES (NULL, 'one')",
        ],
    )
    monkeypatch.setattr(sys, "argv", ["sqlite.fix.id.autoincrement.py", str(path), "t"])

    with pytest.raises(SystemExit) as excinfo:
        fixer.main()

    assert excinfo.value.code == 0
    assert rows(path) == [(1, "one")]
