#!/usr/bin/env pytest

"""Tests for the local SQLite analyzer used by ``sqlite.diskusage.py``."""

import sqlite3

import pytest


@pytest.fixture
def diskusage(load_script):
    return load_script("sqlite.diskusage.py")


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


def table_item(tree, name):
    """Return the table node called *name* from a structure tree."""
    for item in tree["items"]:
        if item["type"] == "table" and item["table_name"] == name:
            return item
    raise AssertionError(f"table {name!r} not found in {tree['items']!r}")


def column_item(table, name):
    """Return the column node called *name* from a table node."""
    for item in table["items"]:
        if item["type"] == "column" and item["name"] == name:
            return item
    raise AssertionError(f"column {name!r} not found in {table['items']!r}")


@pytest.mark.parametrize(
    ("size", "expected"),
    [
        (0, "0B"),
        (1, "1B"),
        (1023, "1023B"),
        (1024, "1.0K"),
        (1536, "1.5K"),
        (1024 * 1024 - 1, "1024.0K"),
        (1024 * 1024, "1.0M"),
        (1024 * 1024 * 1024 - 1, "1024.0M"),
        (1024 * 1024 * 1024, "1.0G"),
        (3 * 1024 * 1024 * 1024, "3.0G"),
    ],
)
def test_format_size_boundaries(diskusage, size, expected):
    assert diskusage.format_size(size) == expected


@pytest.mark.parametrize(
    ("count", "width", "expected"),
    [
        (None, 10, " " * 10),
        (None, 3, "   "),
        (0, 10, "         0"),
        (0, 3, "  0"),
        (7, 10, "         7"),
        (1234567, 10, " 1,234,567"),
        (1234567, 3, "1,234,567"),
    ],
)
def test_format_row_count(diskusage, count, width, expected):
    assert diskusage.format_row_count(count, width) == expected


def test_quote_identifier_escapes_double_quotes(diskusage):
    assert diskusage.quote_identifier("plain") == '"plain"'
    assert diskusage.quote_identifier('a"b') == '"a""b"'


def test_get_column_stats_mixed_values(diskusage, tmp_path):
    path = create_database(
        tmp_path / "mixed.db",
        [
            "CREATE TABLE t (value)",
            "INSERT INTO t VALUES (NULL), (0), ('')",
            "INSERT INTO t VALUES ('text')",
            "INSERT INTO t VALUES (12)",
        ],
    )
    analyzer = diskusage.SQLiteAnalyzer(path)

    assert analyzer.get_column_stats("t", "value", 5) == (1, 1, 1, 4)


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ((None, None), (2, 0, 0, 0)),
        ((0, 0, 0), (0, 3, 0, 3)),
        (("", ""), (0, 0, 2, 2)),
        (("one", "two"), (0, 0, 0, 2)),
        ((-1, 2.5), (0, 0, 0, 2)),
    ],
)
def test_get_column_stats_typed_columns(diskusage, tmp_path, values, expected):
    path = tmp_path / "typed.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t (value)")
    conn.executemany("INSERT INTO t VALUES (?)", [(value,) for value in values])
    conn.commit()
    conn.close()
    analyzer = diskusage.SQLiteAnalyzer(path)

    assert analyzer.get_column_stats("t", "value", len(values)) == expected


def test_get_column_stats_declared_numeric_and_text_columns(diskusage, tmp_path):
    path = create_database(
        tmp_path / "declared.db",
        [
            "CREATE TABLE t (number INTEGER, label TEXT)",
            "INSERT INTO t VALUES (0, '')",
            "INSERT INTO t VALUES (NULL, 'x')",
            "INSERT INTO t VALUES (5, '   ')",
        ],
    )
    analyzer = diskusage.SQLiteAnalyzer(path)

    assert analyzer.get_column_stats("t", "number", 3) == (1, 1, 0, 2)
    assert analyzer.get_column_stats("t", "label", 3) == (0, 0, 1, 3)


def test_get_column_stats_zero_row_table(diskusage, tmp_path):
    path = create_database(tmp_path / "empty.db", ["CREATE TABLE t (value TEXT)"])
    analyzer = diskusage.SQLiteAnalyzer(path)

    assert analyzer.get_column_stats("t", "value", 0) == (0, 0, 0, 0)


def test_get_column_stats_falls_back_when_query_fails(diskusage, tmp_path):
    class ExplodingCursor:
        def execute(self, *args, **kwargs):
            raise sqlite3.OperationalError("incompatible comparison")

    path = create_database(tmp_path / "fallback.db", ["CREATE TABLE t (value TEXT)"])
    analyzer = diskusage.SQLiteAnalyzer(path)
    analyzer.cursor = ExplodingCursor()

    assert analyzer.get_column_stats("t", "value", 9) == (9, 0, 0, 0)


def test_get_column_stats_missing_table_falls_back(diskusage, tmp_path):
    path = create_database(
        tmp_path / "missing_table.db", ["CREATE TABLE t (value TEXT)"]
    )
    analyzer = diskusage.SQLiteAnalyzer(path)

    assert analyzer.get_column_stats("does_not_exist", "value", 4) == (4, 0, 0, 0)


def test_get_database_structure_reports_rows_columns_and_indexes(diskusage, tmp_path):
    path = create_database(
        tmp_path / "structure.db",
        [
            "CREATE TABLE media (id INTEGER PRIMARY KEY, title TEXT NOT NULL, year INTEGER)",
            "CREATE UNIQUE INDEX media_title_idx ON media (title)",
            "CREATE INDEX media_title_year_idx ON media (title, year)",
            "INSERT INTO media VALUES (1, 'Alpha', 2001)",
            "INSERT INTO media VALUES (2, 'Beta', NULL)",
        ],
    )
    analyzer = diskusage.SQLiteAnalyzer(path)

    tree = analyzer.get_database_structure()
    media = table_item(tree, "media")

    assert tree["name"] == "structure.db"
    assert tree["type"] == "database"
    assert tree["row_count"] is None
    assert media["row_count"] == 2

    title = column_item(media, "title")
    assert title["info"] == "Type: TEXT, PK: No"
    assert title["row_count"] == 2
    assert title["null_count"] == 0
    assert title["present_count"] == 2
    assert title["single_index"]["name"] == "media_title_idx"
    assert title["index_size"] == title["single_index"]["size"]
    assert title["size"] == title["data_size"] + title["index_size"]

    year = column_item(media, "year")
    assert year["null_count"] == 1
    assert year["present_count"] == 1
    assert year["single_index"] is None

    multi = [item for item in media["items"] if item["type"] == "index"]
    assert [item["name"] for item in multi] == ["media_title_year_idx"]
    assert multi[0]["table_name"] == "media"
    assert multi[0]["row_count"] is None
    assert multi[0]["info"] == "Unique: 0, Columns: title, year"


def test_get_database_structure_excludes_internal_tables(diskusage, tmp_path):
    path = create_database(
        tmp_path / "internal.db",
        [
            "CREATE TABLE logs (id INTEGER PRIMARY KEY AUTOINCREMENT, message TEXT)",
            "INSERT INTO logs (message) VALUES ('one')",
        ],
    )
    raw = sqlite3.connect(path)
    assert raw.execute(
        "SELECT name FROM sqlite_master WHERE name LIKE 'sqlite_%'"
    ).fetchall() == [("sqlite_sequence",)]
    raw.close()

    analyzer = diskusage.SQLiteAnalyzer(path)
    tree = analyzer.get_database_structure()

    names = [item["table_name"] for item in tree["items"] if item["type"] == "table"]
    assert names == ["logs"]
    assert all(not name.startswith("sqlite_") for name in names)


def test_get_database_structure_adds_overhead_for_empty_database(diskusage, tmp_path):
    path = tmp_path / "empty.db"
    sqlite3.connect(path).close()

    analyzer = diskusage.SQLiteAnalyzer(path)
    tree = analyzer.get_database_structure()

    assert tree["size"] == path.stat().st_size
    assert [item["type"] for item in tree["items"]] == ["overhead"]
    assert tree["items"][0]["size"] == tree["size"]


def test_get_database_structure_missing_file(diskusage, tmp_path):
    path = tmp_path / "gone.db"
    path.write_bytes(b"")
    analyzer = diskusage.SQLiteAnalyzer(path)
    path.unlink()

    with pytest.raises(FileNotFoundError, match="Database file not found"):
        analyzer.get_database_structure()


def test_get_database_structure_quotes_reserved_and_spaced_names(diskusage, tmp_path):
    path = create_database(
        tmp_path / "quoted.db",
        [
            'CREATE TABLE "select" ("id" INTEGER PRIMARY KEY, "my col" TEXT)',
            "INSERT INTO \"select\" (\"my col\") VALUES ('one'), ('two')",
            'CREATE INDEX "index on col" ON "select" ("my col")',
            'CREATE TABLE "space table" ("key word" TEXT, "quote""col" TEXT)',
            "INSERT INTO \"space table\" VALUES ('a', 'b')",
        ],
    )
    analyzer = diskusage.SQLiteAnalyzer(path)
    tree = analyzer.get_database_structure()

    reserved = table_item(tree, "select")
    assert "ERROR" not in reserved["name"]
    assert reserved["row_count"] == 2
    my_col = column_item(reserved, "my col")
    assert my_col["present_count"] == 2
    assert my_col["single_index"]["name"] == "index on col"

    spaced = table_item(tree, "space table")
    assert spaced["row_count"] == 1
    assert column_item(spaced, "key word")["present_count"] == 1
    assert column_item(spaced, 'quote"col')["present_count"] == 1


def test_get_database_structure_uses_numeric_size_for_null_heavy_column(
    diskusage, tmp_path
):
    path = create_database(
        tmp_path / "numeric.db",
        [
            "CREATE TABLE metrics (id INTEGER PRIMARY KEY, score INTEGER)",
            "INSERT INTO metrics (id) VALUES (1)",
        ],
    )
    analyzer = diskusage.SQLiteAnalyzer(path)
    metrics = table_item(analyzer.get_database_structure(), "metrics")

    score = column_item(metrics, "score")
    assert score["null_count"] == 1
    assert score["present_count"] == 0
    assert score["data_size"] == metrics["row_count"] * 4


def test_get_database_structure_zero_row_tables(diskusage, tmp_path):
    path = create_database(
        tmp_path / "zero.db",
        [
            "CREATE TABLE empty_one (value TEXT)",
            "CREATE TABLE empty_two (value INTEGER)",
        ],
    )
    analyzer = diskusage.SQLiteAnalyzer(path)
    tree = analyzer.get_database_structure()

    for table in tree["items"]:
        if table["type"] != "table":
            continue
        assert table["row_count"] == 0
        assert table["size"] == 0
        for column in table["items"]:
            assert column["size"] == 0


def test_get_table_warnings_ignores_empty_and_loose_tables(diskusage, tmp_path):
    path = create_database(
        tmp_path / "warnings_plain.db",
        [
            "CREATE TABLE empty_table (value TEXT)",
            "CREATE TABLE loose_table (name TEXT, score INTEGER)",
            "INSERT INTO loose_table VALUES (NULL, NULL), ('same', 1), ('same', 1)",
        ],
    )
    analyzer = diskusage.SQLiteAnalyzer(path)

    assert analyzer.get_table_warnings("empty_table") == []
    assert analyzer.get_table_warnings("loose_table") == []


def test_get_table_warnings_reports_multi_column_index_and_foreign_key(
    diskusage, tmp_path
):
    path = create_database(
        tmp_path / "warnings_deps.db",
        [
            "CREATE TABLE parent (id INTEGER PRIMARY KEY)",
            (
                "CREATE TABLE child (parent_id INTEGER, a TEXT, b TEXT,"
                " FOREIGN KEY (parent_id) REFERENCES parent(id))"
            ),
            "CREATE INDEX child_single ON child (a)",
            "CREATE INDEX child_multi ON child (a, b)",
        ],
    )
    analyzer = diskusage.SQLiteAnalyzer(path)

    warnings = analyzer.get_table_warnings("child")

    assert warnings == [
        "Multi-column indexes: child_multi",
        "Outbound Foreign Keys: references parent(id)",
    ]


def test_execute_drop_removes_column_and_its_single_index(diskusage, tmp_path):
    path = create_database(
        tmp_path / "drop_column.db",
        [
            "CREATE TABLE media (id INTEGER PRIMARY KEY, title TEXT, extra TEXT)",
            "CREATE INDEX media_title_idx ON media (title)",
            "INSERT INTO media VALUES (1, 'Alpha', 'keep')",
        ],
    )
    analyzer = diskusage.SQLiteAnalyzer(path)
    column = column_item(
        table_item(analyzer.get_database_structure(), "media"), "title"
    )

    success, message = analyzer.execute_drop(column)

    assert success is True
    assert message == "Dropped column 'title' (and index 'media_title_idx')."
    columns = [
        row[1] for row in sqlite3.connect(path).execute("PRAGMA table_info(media)")
    ]
    assert columns == ["id", "extra"]
    indexes = (
        sqlite3.connect(path)
        .execute("SELECT name FROM sqlite_master WHERE type='index'")
        .fetchall()
    )
    assert indexes == []


def test_execute_drop_removes_table(diskusage, tmp_path):
    path = create_database(
        tmp_path / "drop_table.db",
        ["CREATE TABLE gone (id INTEGER)", "CREATE TABLE kept (id INTEGER)"],
    )
    analyzer = diskusage.SQLiteAnalyzer(path)
    table = table_item(analyzer.get_database_structure(), "gone")

    success, message = analyzer.execute_drop(table)

    assert success is True
    assert message == "Dropped table 'gone'."
    names = {
        row[0]
        for row in sqlite3.connect(path).execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    assert names == {"kept"}


def test_execute_drop_removes_multi_column_index(diskusage, tmp_path):
    path = create_database(
        tmp_path / "drop_index.db",
        [
            "CREATE TABLE media (a TEXT, b TEXT)",
            "CREATE INDEX media_multi ON media (a, b)",
        ],
    )
    analyzer = diskusage.SQLiteAnalyzer(path)
    media = table_item(analyzer.get_database_structure(), "media")
    index = next(item for item in media["items"] if item["type"] == "index")

    success, message = analyzer.execute_drop(index)

    assert success is True
    assert message == "Dropped index 'media_multi'."
    indexes = (
        sqlite3.connect(path)
        .execute("SELECT name FROM sqlite_master WHERE type='index'")
        .fetchall()
    )
    assert indexes == []


def test_execute_drop_rejects_unknown_entity_type(diskusage, tmp_path):
    path = create_database(tmp_path / "drop_unknown.db", ["CREATE TABLE t (a TEXT)"])
    analyzer = diskusage.SQLiteAnalyzer(path)

    success, message = analyzer.execute_drop({"type": "overhead", "name": "x"})

    assert success is False
    assert message == "Cannot drop entity of type 'overhead'."


def test_execute_drop_reports_sql_error_and_rolls_back(diskusage, tmp_path):
    path = create_database(tmp_path / "drop_error.db", ["CREATE TABLE t (a TEXT)"])
    analyzer = diskusage.SQLiteAnalyzer(path)

    success, message = analyzer.execute_drop(
        {"type": "column", "name": "missing", "table_name": "t"}
    )

    assert success is False
    assert message.startswith("SQL Error:")
    columns = [row[1] for row in sqlite3.connect(path).execute("PRAGMA table_info(t)")]
    assert columns == ["a"]
