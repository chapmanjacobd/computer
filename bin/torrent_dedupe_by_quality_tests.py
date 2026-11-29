#!/usr/bin/env pytest

"""Tests for ``torrent.dedupe.by.quality``."""

import sqlite3
from types import SimpleNamespace

import pytest

QUALITY_EXPECTATIONS = {
    "576p": 0,
    "540p": 1,
    "720p": 2,
    "480p": 3,
    "hdtv": 4,
    "1080p": 5,
    "1080": 6,
    "x265": 7,
    "x264": 8,
    "h264": 9,
    "web-dl": 10,
    "web.dl": 12,
    "web": 12,
    "webrip": 12,
    "bdrip": 14,
    "brrip": 15,
    "dvd": 16,
    "dvdrip": 16,
    "hdrip": 18,
    "hd": 19,
    "720i": 20,
    "540i": 21,
    "480i": 22,
    "1080i": 6,
    "xvid": 24,
    "divx6": 25,
    "divx521": 26,
    "divx511": 27,
    "divx5": 28,
    "divx": 29,
    "2160p": 30,
    "uhdtv": 4,
    "4k": 32,
    "dvb": 33,
    "pdtv": 34,
    "tvcap": 35,
    "vhsrip": 36,
    "ac3": 37,
    "aac": 38,
    "mp3": 39,
    "mg2": 40,
}


@pytest.fixture
def dedupe(load_script):
    return load_script("torrent.dedupe.by.quality")


def make_media_database(path, paths):
    connection = sqlite3.connect(path)
    connection.execute(
        "CREATE TABLE media (path TEXT NOT NULL, time_deleted INTEGER DEFAULT 0)"
    )
    connection.executemany("INSERT INTO media (path) VALUES (?)", [(p,) for p in paths])
    connection.commit()
    connection.close()


@pytest.mark.parametrize(("quality", "expected"), QUALITY_EXPECTATIONS.items())
def test_prioritize_resolution_covers_every_quality(dedupe, quality, expected):
    assert dedupe.prioritize_resolution(f"Movie.{quality}.torrent") == expected


def test_prioritize_resolution_is_case_insensitive(dedupe):
    assert dedupe.prioritize_resolution("MOVIE.1080P.BLURAY.TORRENT") == 5


def test_prioritize_resolution_returns_sentinel_without_marker(dedupe):
    assert dedupe.prioritize_resolution("Movie.Unknown.Release.torrent") == len(
        dedupe.QUALITIES
    )


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("Show.Name.S01E02.1080p.WEB-DL.x264.torrent", "Show Name S01E02"),
        ("Movie.2020.Part.1.720p.BluRay.torrent", "Movie 2020 Part 1"),
        (
            "Some.Movie.2019.1080p.BluRay.x264-GROUP.torrent",
            "Some Movie 2019",
        ),
        ("dir/Show.Name.S01E02.1080p.WEB-DL.x264.torrent", "Show Name S01E02"),
        ("Show.S01E01.mkv.mkv.720p.torrent", "Show S01E01 mkv"),
    ],
)
def test_extract_base_name(dedupe, path, expected):
    assert dedupe.extract_base_name(path) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Show.S01E02", "S1E2"),
        ("Show.S1E2", "S1E2"),
        ("Show.2020.S01E02", "YNOYEAR.A2020.S1E2"),
        ("Show.1of10", "YNOYEAR.ANOSERIES.1of10"),
        ("Show.2020.1of10", "YNOYEAR.A2020.1of10"),
        ("Show.Part2", "YNOYEAR.ANOSERIES.Part2"),
        ("Show.2020.Part2", "YNOYEAR.A2020.Part2"),
        ("Show.Episode3", "Ep3"),
        ("Show.E03", "Ep3"),
        ("Series.2.E03", "YNOYEAR.A2.Ep3"),
        ("Nothing", None),
    ],
)
def test_seep(dedupe, name, expected):
    assert dedupe.seep(name) == expected


def test_group_episodes_preserves_order_and_groups_duplicates(dedupe):
    bases = [
        "Show.S01E01",
        "Other",
        "Show.S01E02",
        "Show.S01E01",
    ]

    assert dedupe.group_episodes(bases) == [
        ["Show.S01E01", "Show.S01E01"],
        ["Other"],
        ["Show.S01E02"],
    ]


def test_cluster_paths_groups_exact_base_names(dedupe):
    paths = [
        "a/Movie.2020.1080p.torrent",
        "b/Movie.2020.720p.torrent",
        "c/Other.1080p.torrent",
        "d/Show.S01E01.720p.torrent",
    ]

    clusters = dedupe.cluster_paths(SimpleNamespace(similar=None), paths)

    assert clusters == [["a/Movie.2020.1080p.torrent", "b/Movie.2020.720p.torrent"]]


def test_cluster_paths_uses_similarity_threshold(dedupe):
    paths = [
        "a/The.Movie.2020.1080p.torrent",
        "b/The.Movie.2020.720p.torrent",
        "c/Unrelated.1080p.torrent",
    ]

    clusters = dedupe.cluster_paths(SimpleNamespace(similar=80), paths)

    assert clusters == [
        ["a/The.Movie.2020.1080p.torrent", "b/The.Movie.2020.720p.torrent"]
    ]


def test_dedupe_database_marks_duplicates_deleted(
    dedupe, tmp_path, monkeypatch, capsys
):
    paths = [
        "a/Movie.2020.1080p.torrent",
        "b/Movie.2020.720p.torrent",
        "c/Other.1080p.torrent",
    ]
    database = tmp_path / "media.db"
    make_media_database(database, paths)
    confirmations = []

    def confirm(message):
        confirmations.append(message)
        return True

    monkeypatch.setattr(dedupe.devices, "confirm", confirm)

    dedupe.dedupe_database(SimpleNamespace(database=str(database), similar=None))

    output = capsys.readouterr().out
    assert "ORIGINAL: b/Movie.2020.720p.torrent" in output
    assert "MATCHING: a/Movie.2020.1080p.torrent" in output
    assert confirmations == ["Mark 1 as deleted?"]

    connection = sqlite3.connect(database)
    deleted = dict(
        connection.execute("SELECT path, time_deleted FROM media").fetchall()
    )
    connection.close()
    assert deleted["b/Movie.2020.720p.torrent"] == 0
    assert deleted["c/Other.1080p.torrent"] == 0
    assert deleted["a/Movie.2020.1080p.torrent"] > 0


def test_dedupe_database_keeps_duplicates_when_declined(dedupe, tmp_path, monkeypatch):
    database = tmp_path / "media.db"
    make_media_database(
        database,
        ["a/Movie.2020.1080p.torrent", "b/Movie.2020.720p.torrent"],
    )
    monkeypatch.setattr(dedupe.devices, "confirm", lambda message: False)

    dedupe.dedupe_database(SimpleNamespace(database=str(database), similar=None))

    connection = sqlite3.connect(database)
    deleted = connection.execute("SELECT time_deleted FROM media").fetchall()
    connection.close()
    assert deleted == [(0,), (0,)]


def test_dedupe_database_reports_when_nothing_matches(
    dedupe, tmp_path, monkeypatch, capsys
):
    database = tmp_path / "media.db"
    make_media_database(database, ["a/Only.1080p.torrent"])
    monkeypatch.setattr(
        dedupe.devices,
        "confirm",
        lambda message: pytest.fail("confirm should not be called"),
    )

    dedupe.dedupe_database(SimpleNamespace(database=str(database), similar=None))

    assert "No duplicates found" in capsys.readouterr().out
