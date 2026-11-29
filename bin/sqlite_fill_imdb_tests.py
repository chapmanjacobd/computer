#!/usr/bin/env pytest

"""Tests for ``sqlite.fill.imdb`` without any network access."""

import gzip
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def imdb(load_script):
    return load_script("sqlite.fill.imdb")


def write_tsv(path, header, rows):
    """Write a gzipped TSV file with *header* and *rows*."""
    with gzip.open(path, "wt", encoding="utf-8", newline="") as f:
        f.write("\t".join(header) + "\n")
        for row in rows:
            f.write("\t".join(row) + "\n")
    return path


@pytest.fixture
def dataset(tmp_path):
    """Return paths to small local copies of the three IMDb datasets."""
    data = tmp_path / "data"
    data.mkdir()

    paths = {
        "basics": write_tsv(
            data / "title.basics.tsv.gz",
            [
                "tconst",
                "titleType",
                "primaryTitle",
                "originalTitle",
                "startYear",
                "runtimeMinutes",
                "genres",
            ],
            [
                [
                    "tt1",
                    "movie",
                    "The Matrix",
                    "The Matrix",
                    "1999",
                    "136",
                    "Action,Sci-Fi",
                ],
                [
                    "tt2",
                    "movie",
                    "The Matrix Reloaded",
                    "The Matrix Reloaded",
                    "2003",
                    "138",
                    "Action,Sci-Fi",
                ],
                ["tt3", "tvSeries", "Friends", "Friends", "1994", "22", "Comedy"],
                [
                    "tt4",
                    "tvEpisode",
                    "The One with the Sonogram",
                    "The One with the Sonogram",
                    "1994",
                    "22",
                    "Comedy",
                ],
                ["tt5", "movie", "Spider-Man", "Spider-Man", "2002", "121", "Action"],
                [
                    "tt6",
                    "movie",
                    "Spider-Man 2",
                    "Spider-Man 2",
                    "2004",
                    "127",
                    "Action",
                ],
                ["tt7", "movie", "Heat", "Heat", "1995", "170", "Crime"],
                [
                    "tt8",
                    "movie",
                    "The Matrix 1999",
                    "The Matrix 1999",
                    "1999",
                    "100",
                    "Documentary",
                ],
                ["tt9", "movie", "The Thing", "The Thing", "1982", "109", "Horror"],
                ["tt10", "movie", "The Thing", "The Thing", "2011", "103", "Horror"],
                [
                    "tt11",
                    "tvSeries",
                    "Battlestar Galactica",
                    "Battlestar Galactica",
                    "1978",
                    "60",
                    "Sci-Fi",
                ],
                [
                    "tt12",
                    "tvSeries",
                    "Battlestar Galactica",
                    "Battlestar Galactica",
                    "2004",
                    "44",
                    "Drama",
                ],
                ["tt13", "tvMovie", "The Stand", "The Stand", "1994", "90", "Horror"],
                [
                    "tt14",
                    "movie",
                    "Amélie",
                    "Le Fabuleux Destin d'Amélie Poulain",
                    "2001",
                    "122",
                    "Comedy,Romance",
                ],
                ["tt15", "movie", "Spider Man", "Spider Man", "2019", "121", "Action"],
            ],
        ),
        "akas": write_tsv(
            data / "title.akas.tsv.gz",
            [
                "titleId",
                "ordering",
                "title",
                "region",
                "language",
                "isOriginalTitle",
                "attributes",
                "types",
            ],
            [
                ["tt1", "1", "Matrix", "DE", "de", "0", r"\N", r"\N"],
                [
                    "tt14",
                    "1",
                    "Die fabelhafte Welt der Amélie",
                    "DE",
                    "de",
                    "0",
                    r"\N",
                    r"\N",
                ],
            ],
        ),
        "ratings": write_tsv(
            data / "title.ratings.tsv.gz",
            ["tconst", "averageRating", "numVotes"],
            [
                ["tt1", "8.7", "2000000"],
                ["tt2", "7.2", "400000"],
                ["tt3", "8.9", "1000000"],
                ["tt4", "8.1", "5000"],
                ["tt5", "7.4", "800000"],
                ["tt6", "7.3", "600000"],
                ["tt7", "8.3", "700000"],
                ["tt8", "5.0", "12"],
                ["tt9", "8.2", "450000"],
                ["tt10", "6.2", "150000"],
                ["tt11", "8.5", "10000"],
                ["tt12", "8.8", "90000"],
                ["tt13", "7.0", "20000"],
                ["tt14", "8.3", "800000"],
                ["tt15", "6.0", "1000"],
            ],
        ),
    }
    return paths


@pytest.fixture
def cache(tmp_path, monkeypatch):
    """Point the module's cache at a temporary directory."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    cache = tmp_path / "imdb"
    cache.mkdir()
    return cache


@pytest.fixture
def index(imdb, dataset, cache):
    """Build a local index and return an open connection to it."""
    db_path = imdb.build_index(dataset, SimpleNamespace(rebuild_index=True))
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def make_args(db, **overrides):
    """Build an arguments namespace accepted by ``enrich``."""
    values = {
        "db": str(db),
        "table": "media",
        "force": False,
        "refresh": False,
        "rebuild_index": False,
        "max_age": 0,
        "dry_run": False,
        "verbose": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, ""),
        ("", ""),
        ("The Matrix!", "the matrix"),
        ("  Hello__World  ", "hello world"),
        ("Spider-Man: No Way Home", "spider man no way home"),
        ("Amélie", "am lie"),
    ],
)
def test_norm(imdb, value, expected):
    assert imdb.norm(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, ""),
        ("", ""),
        ("The Matrix", "matrix"),
        ("A Quiet Place", "quiet place"),
        ("An Education", "education"),
        ("Theatre", "theatre"),
    ],
)
def test_norm_short(imdb, value, expected):
    assert imdb.norm_short(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, "0 B"),
        (512, "512 B"),
        (1024, "1.0 KiB"),
        (1536, "1.5 KiB"),
        (1024**2, "1.0 MiB"),
        (1024**3, "1.0 GiB"),
        (2 * 1024**3, "2.0 GiB"),
    ],
)
def test_human(imdb, value, expected):
    assert imdb.human(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ("", None),
        ("12", 12),
        (" 12 ", 12),
        ("3.5", None),
        ("abc", None),
        (7, 7),
        (7.9, 7),
    ],
)
def test_to_int(imdb, value, expected):
    assert imdb.to_int(value) == expected


def test_parse_tsv_headers_missing_columns_and_markers(imdb, tmp_path):
    path = write_tsv(
        tmp_path / "sample.tsv.gz",
        ["tconst", "titleType", "primaryTitle"],
        [
            ["tt1", "movie", "The Matrix"],
            ["tt2", "short", r"\N"],
            ["tt3", "short", ""],
            ["tt4", "movie"],
            [],
            ["tt5", "movie", "Heat", "extra"],
        ],
    )

    rows = list(imdb.parse_tsv(path, {"tconst": "id", "primaryTitle": "title"}))

    assert rows == [
        {"id": "tt1", "title": "The Matrix"},
        {"id": "tt2", "title": None},
        {"id": "tt3", "title": ""},
        {"id": "tt4"},
        {"id": "tt5", "title": "Heat"},
    ]


def test_parse_tsv_ignores_columns_missing_from_header(imdb, tmp_path):
    path = write_tsv(
        tmp_path / "narrow.tsv.gz",
        ["tconst"],
        [["tt1"]],
    )

    rows = list(imdb.parse_tsv(path, {"tconst": "id", "primaryTitle": "title"}))

    assert rows == [{"id": "tt1"}]


def test_parse_tsv_empty_file_yields_nothing(imdb, tmp_path):
    path = tmp_path / "empty.tsv.gz"
    with gzip.open(path, "wt", encoding="utf-8"):
        pass

    assert list(imdb.parse_tsv(path, {"tconst": "id"})) == []


def test_build_index_stores_titles_ratings_and_akas(imdb, dataset, cache):
    db_path = imdb.build_index(dataset, SimpleNamespace(rebuild_index=True))

    assert Path(db_path) == cache / imdb.INDEX_DB
    assert (cache / imdb.STAMP_FILE).exists()

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        assert conn.execute("SELECT COUNT(*) FROM titles").fetchone()[0] == 15
        matrix = conn.execute("SELECT * FROM titles WHERE tconst = 'tt1'").fetchone()
        assert matrix["title_type"] == "movie"
        assert matrix["primary_title"] == "The Matrix"
        assert matrix["norm_title"] == "the matrix"
        assert matrix["norm_original"] == "the matrix"
        assert matrix["start_year"] == 1999
        assert matrix["runtime_minutes"] == 136
        assert matrix["genres"] == "Action,Sci-Fi"
        assert matrix["rating"] == 8.7
        assert matrix["votes"] == 2000000

        spider = conn.execute("SELECT * FROM titles WHERE tconst = 'tt5'").fetchone()
        assert spider["norm_title"] == "spider man"

        amelie = conn.execute("SELECT * FROM titles WHERE tconst = 'tt14'").fetchone()
        assert amelie["norm_original"] == "le fabuleux destin d am lie poulain"

        akas = conn.execute(
            "SELECT tconst, norm_title FROM akas ORDER BY tconst"
        ).fetchall()
        assert [(row["tconst"], row["norm_title"]) for row in akas] == [
            ("tt1", "matrix"),
            ("tt14", "die fabelhafte welt der am lie"),
        ]
    finally:
        conn.close()


def test_build_index_uses_cached_index(imdb, dataset, cache):
    args = SimpleNamespace(rebuild_index=False)
    first = imdb.build_index(dataset, args)
    marker = cache / "marker"

    marker.write_text("kept")

    assert imdb.build_index(dataset, args) == first
    assert marker.read_text() == "kept"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Movie.Name.2010.1080p.BluRay.x264-GROUP", "Movie Name 2010 GROUP"),
        ("[Group] Show (2019) 720p", "Show"),
        ("The_Matrix-1999", "The Matrix 1999"),
        ("Some.Release.WEB-DL", "Some Release"),
        ("  A   B  ", "A B"),
    ],
)
def test_clean_title_str(imdb, value, expected):
    assert imdb.clean_title_str(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("The Matrix (1999) 1080p", "The Matrix"),
        ("Movie Name - 2010 - 1080p", "Movie Name"),
        ("Show | Episode", "Show"),
        ("Title 1999", "Title"),
        ("Movie.Name.2010", "Movie Name"),
        ("A - B - C", "A"),
        (None, ""),
    ],
)
def test_extract_title(imdb, value, expected):
    assert imdb.extract_title(value) == expected


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (
            "Movie.Name.2010.1080p.BluRay.x264-GROUP.mkv",
            ("Movie Name", 2010, False, None),
        ),
        ("The_Matrix_1999.mkv", ("The Matrix", 1999, False, None)),
        ("Film.2020.h264.mp4", ("Film", 2020, False, None)),
        ("Movie.2010.h264-GROUP.mkv", ("Movie", 2010, False, None)),
        (
            "Friends.S01E05.The.One.with.the.Sonogram.mkv",
            ("The One with the Sonogram", None, True, "Friends"),
        ),
        ("Friends.S01E05.720p.mkv", ("", None, True, "Friends")),
    ],
)
def test_parse_filename(imdb, tmp_path, path, expected):
    assert imdb.parse_filename(tmp_path / path) == expected


def test_parse_filename_prefers_filename_year_and_uses_parent_year(imdb, tmp_path):
    parent_year = tmp_path / "1994"
    parent_year.mkdir()
    assert imdb.parse_filename(parent_year / "Friends.S01E05.mkv") == (
        "",
        1994,
        True,
        "Friends",
    )

    nested = tmp_path / "2011"
    nested.mkdir()
    assert imdb.parse_filename(nested / "Film.Title.2010.720p.mkv") == (
        "Film Title",
        2010,
        False,
        None,
    )


def score_row(**overrides):
    """Return a title row suitable for ``score_title``."""
    row = {
        "norm_title": "heat",
        "norm_original": "heat",
        "title_type": "movie",
        "start_year": 1995,
        "votes": 50000,
    }
    row.update(overrides)
    return row


@pytest.mark.parametrize(
    ("row", "norm_title", "year", "is_episode", "expected"),
    [
        (score_row(), "heat", 1995, False, 162.5),
        (score_row(norm_title="heat 1995"), "heat", 1995, False, 122.5),
        (score_row(title_type="tvEpisode"), "heat", 1995, True, 167.5),
        (score_row(title_type="movie"), "heat", 1995, True, 147.5),
        (score_row(title_type="tvSeries"), "heat", 1995, False, 132.5),
        (score_row(start_year=1996), "heat", 1995, False, 137.5),
        (score_row(start_year=1997), "heat", 1995, False, 117.5),
        (score_row(start_year=1998), "heat", 1995, False, 117.5),
        (score_row(start_year=2005), "heat", 1995, False, 92.5),
        (score_row(votes=None), "heat", 1995, False, 160.0),
        (score_row(votes=500000), "heat", 1995, False, 165.0),
    ],
)
def test_score_title(imdb, row, norm_title, year, is_episode, expected):
    assert imdb.score_title(row, norm_title, year, is_episode) == pytest.approx(
        expected
    )


def test_find_best_matches_titles_and_akas(imdb, index):
    assert imdb.find_best(index.cursor(), "heat", 1995)["tconst"] == "tt7"
    assert imdb.find_best(index.cursor(), "matrix", 1999)["tconst"] == "tt1"


def test_find_best_uses_year_to_disambiguate(imdb, index):
    cur = index.cursor()

    assert imdb.find_best(cur, "the thing", 1982)["tconst"] == "tt9"
    assert imdb.find_best(cur, "the thing", 2011)["tconst"] == "tt10"
    assert imdb.find_best(cur, "spider man", 2002)["tconst"] == "tt5"
    assert imdb.find_best(cur, "spider man", 2019)["tconst"] == "tt15"


def test_find_best_handles_punctuation_and_year_suffix_regression(imdb, index):
    cur = index.cursor()

    assert imdb.find_best(cur, imdb.norm("Spider-Man"), 2002)["tconst"] == "tt5"
    assert imdb.find_best(cur, "spider man 2", 2004)["tconst"] == "tt6"
    assert imdb.find_best(cur, "the matrix", 1999)["tconst"] == "tt1"
    assert imdb.find_best(cur, "the matrix 1999", 1999)["tconst"] == "tt8"


def test_find_best_episode_and_no_match(imdb, index):
    cur = index.cursor()

    episode = imdb.find_best(cur, "the one with the sonogram", 1994, is_episode=True)
    assert episode["tconst"] == "tt4"
    assert imdb.find_best(cur, "nonexistent title", None) is None
    assert imdb.find_best(cur, "hi", None) is None
    assert imdb.find_best(cur, "", None) is None


def test_find_series(imdb, index):
    cur = index.cursor()

    assert imdb.find_series(cur, "friends", 1994)["tconst"] == "tt3"
    assert imdb.find_series(cur, "battlestar galactica", 1978)["tconst"] == "tt11"
    assert imdb.find_series(cur, "battlestar galactica", 2004)["tconst"] == "tt12"
    assert imdb.find_series(cur, "the stand", 1994)["tconst"] == "tt13"
    assert imdb.find_series(cur, "heat", 1995) is None
    assert imdb.find_series(cur, "nonexistent series", None) is None
    assert imdb.find_series(cur, "hi", None) is None


@pytest.mark.parametrize(
    ("value", "kind", "expected"),
    [
        (None, "text", True),
        (None, "int", True),
        ("", "text", True),
        ("   ", "text", True),
        ("value", "text", False),
        (0, "int", True),
        (1, "int", False),
        (0, "text", False),
    ],
)
def test_is_empty(imdb, value, kind, expected):
    assert imdb.is_empty(value, kind) is expected


def media_database(path):
    """Create a media database with a mix of empty and filled fields."""
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE media (
            id INTEGER PRIMARY KEY,
            path TEXT,
            title TEXT,
            genre TEXT,
            imdb_rating REAL,
            imdb_votes INTEGER,
            year INTEGER
        );
        INSERT INTO media VALUES
            (1, '/videos/The.Matrix.1999.1080p.mkv', NULL, NULL, NULL, NULL, NULL),
            (2, '/videos/Heat.1995.mkv', NULL, '', 5.5, 0, 2000),
            (3, '/videos/Unknown.Movie.2020.mkv', 'Unknown Movie', NULL, NULL, NULL, NULL),
            (4, '/videos/Friends.S01E05.The.One.with.the.Sonogram.mkv',
                NULL, NULL, NULL, NULL, NULL),
            (5, '/videos/Heat.1995.mkv', 'Already', 'Drama', 9.0, 10, 2020);
        """
    )
    conn.commit()
    return conn


def media_rows(db):
    """Return media rows keyed by id."""
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        return {
            row["id"]: dict(row)
            for row in conn.execute(
                "SELECT id, title, genre, imdb_rating, imdb_votes, year FROM media"
            )
        }
    finally:
        conn.close()


@pytest.fixture
def no_network(imdb, dataset, monkeypatch):
    """Replace the download layer with the local dataset."""

    def fail_download(*args, **kwargs):
        raise AssertionError("enrich must not download")

    monkeypatch.setattr(imdb, "download", fail_download)
    monkeypatch.setattr(imdb, "get_files", lambda args: dataset)
    return dataset


def test_enrich_dry_run_changes_no_rows(imdb, tmp_path, cache, no_network):
    db = tmp_path / "media.db"
    media_database(db).close()
    before = media_rows(db)

    imdb.enrich(make_args(db, dry_run=True))

    assert media_rows(db) == before


def test_enrich_fills_only_empty_fields(imdb, tmp_path, cache, no_network):
    db = tmp_path / "media.db"
    media_database(db).close()

    imdb.enrich(make_args(db))

    rows = media_rows(db)
    assert rows[1] == {
        "id": 1,
        "title": "The Matrix",
        "genre": "Action,Sci-Fi",
        "imdb_rating": 8.7,
        "imdb_votes": 2000000,
        "year": 1999,
    }
    assert rows[2]["title"] == "Heat"
    assert rows[2]["genre"] == "Crime"
    assert rows[2]["imdb_rating"] == 5.5
    assert rows[2]["imdb_votes"] == 700000
    assert rows[2]["year"] == 2000
    assert rows[3]["title"] == "Unknown Movie"
    assert rows[3]["genre"] is None
    assert rows[3]["imdb_rating"] is None
    assert rows[4]["title"] == "The One with the Sonogram"
    assert rows[4]["genre"] == "Comedy"
    assert rows[4]["imdb_rating"] == 8.1
    assert rows[4]["imdb_votes"] == 5000
    assert rows[4]["year"] == 1994
    assert rows[5] == {
        "id": 5,
        "title": "Already",
        "genre": "Drama",
        "imdb_rating": 9.0,
        "imdb_votes": 10,
        "year": 2020,
    }


def test_enrich_force_overwrites_existing_fields(imdb, tmp_path, cache, no_network):
    db = tmp_path / "media.db"
    conn = media_database(db)
    conn.execute("UPDATE media SET year = NULL WHERE id = 5")
    conn.commit()
    conn.close()

    imdb.enrich(make_args(db, force=True))

    rows = media_rows(db)
    assert rows[5]["title"] == "Heat"
    assert rows[5]["genre"] == "Crime"
    assert rows[5]["imdb_rating"] == 8.3
    assert rows[5]["imdb_votes"] == 700000
    assert rows[5]["year"] == 1995


def test_enrich_reports_when_nothing_needs_enrichment(
    imdb, tmp_path, cache, no_network, capsys
):
    db = tmp_path / "media.db"
    conn = media_database(db)
    conn.execute(
        "UPDATE media SET title='set', genre='set', imdb_rating=1,"
        " imdb_votes=1, year=2000"
    )
    conn.commit()
    conn.close()

    imdb.enrich(make_args(db))

    assert "No rows need enrichment." in capsys.readouterr().err
