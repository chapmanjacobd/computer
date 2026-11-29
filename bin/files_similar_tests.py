#!/usr/bin/env pytest

"""Tests for ``files.similar``."""

from collections import Counter
from pathlib import Path

import pytest


@pytest.fixture
def similar(load_script):
    return load_script("files.similar")


@pytest.mark.parametrize(
    ("hashes_a", "hashes_b", "expected"),
    [
        ({b"a", b"b"}, {b"a", b"b"}, 1.0),
        ({b"a"}, {b"b"}, 0.0),
        (set(), set(), 0.0),
        (set(), {b"a"}, 0.0),
        ({b"a", b"b", b"c"}, {b"b", b"c", b"d"}, 0.5),
        ({b"a", b"b"}, {b"b"}, 0.5),
    ],
)
def test_jaccard_similarity(similar, hashes_a, hashes_b, expected):
    assert similar.jaccard_similarity(hashes_a, hashes_b) == expected


@pytest.mark.parametrize(
    ("size", "expected_chunks"),
    [
        (5, 1),
        (10, 1),
        (30, 21),
    ],
)
def test_hash_file_chunk_counts(similar, tmp_path, size, expected_chunks):
    path = tmp_path / f"data-{size}"
    path.write_bytes(bytes(range(size)))

    assert len(similar.hash_file(path)) == expected_chunks


def test_hash_file_small_file_returns_whole_contents(similar, tmp_path):
    path = tmp_path / "small"
    path.write_bytes(b"hello")

    assert similar.hash_file(path) == {b"hello"}


def test_hash_file_empty_file(similar, tmp_path):
    path = tmp_path / "empty"
    path.write_bytes(b"")

    assert similar.hash_file(path) == {b""}


def test_hash_file_multiple_chunks_are_windows(similar, tmp_path):
    path = tmp_path / "windows"
    path.write_bytes(bytes(range(12)))

    hashes = similar.hash_file(path, chunk_size=4, num_chunks=100)

    assert hashes == {bytes(range(start, start + 4)) for start in range(9)}


def test_process_file_returns_path_and_hash(similar, tmp_path):
    path = tmp_path / "processed"
    path.write_bytes(b"0123456789")

    processed_path, hashes = similar.process_file(path)

    assert processed_path == path
    assert hashes == {b"0123456789"}


def test_find_similar_files_uses_threshold(similar):
    file_hashes = {
        "a": {b"1", b"2", b"3"},
        "b": {b"2", b"3", b"4"},
        "c": {b"9"},
        "d": {b"1", b"2", b"3"},
    }

    assert similar.find_similar_files(file_hashes, 0.5) == [
        (0.5, "a", "b"),
        (0.5, "b", "d"),
        (1.0, "a", "d"),
    ]


def test_find_similar_files_threshold_is_inclusive(similar):
    file_hashes = {
        "a": {b"1", b"2", b"3"},
        "b": {b"2", b"3", b"4"},
    }

    assert similar.find_similar_files(file_hashes, 0.5) == [(0.5, "a", "b")]
    assert similar.find_similar_files(file_hashes, 0.5001) == []


def test_find_similar_files_with_non_positive_threshold_compares_everything(similar):
    file_hashes = {"a": {b"1"}, "b": {b"2"}, "c": {b"3"}}

    assert similar.find_similar_files(file_hashes, 0) == [
        (0.0, "a", "b"),
        (0.0, "a", "c"),
        (0.0, "b", "c"),
    ]


def test_find_similar_files_handles_empty_input(similar):
    assert similar.find_similar_files({}) == []


def test_yield_files_walks_files_directories_and_duplicates(similar, tmp_path):
    first = tmp_path / "first.txt"
    first.write_text("1")
    nested = tmp_path / "nested"
    nested.mkdir()
    second = nested / "second.txt"
    second.write_text("2")

    yielded = list(
        similar.yield_files([first, tmp_path, tmp_path / "missing", tmp_path])
    )

    assert Counter(yielded) == Counter(
        {
            first: 3,
            second: 2,
        }
    )


@pytest.mark.parametrize(
    ("rotational", "expected"),
    [
        ([True, True], 10),
        ([False, False], 100),
        ([True, False], 10),
        ([None], None),
        ([None, False], None),
        ([], None),
    ],
)
def test_worker_count_uses_storage_type(similar, monkeypatch, rotational, expected):
    results = {f"device-{index}": value for index, value in enumerate(rotational)}
    monkeypatch.setattr(
        similar,
        "rotational_storage",
        lambda path: results[path.name],
    )
    file_paths = [Path(name) for name in results]

    assert similar.worker_count(file_paths) == expected
