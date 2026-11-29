#!/usr/bin/env pytest

"""Tests for the ``stats`` command's pure calculation helpers."""

import argparse
import math
from types import SimpleNamespace

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st


@pytest.fixture
def stats(load_script):
    return load_script("stats")


@pytest.fixture
def make_args(stats):
    """Build an argument namespace with every statistics flag disabled."""

    def build(**overrides):
        values = dict.fromkeys(stats.STAT_NAMES, False)
        values.update(
            verbose=False,
            shell=False,
            delim=None,
            newline=False,
            space=False,
            tab=False,
            sum=False,
            plus=False,
            minus=False,
        )
        values.update(overrides)
        return SimpleNamespace(**values)

    return build


def test_read_values_selects_fields_and_ignores_malformed(stats, tmp_path):
    path = tmp_path / "values.txt"
    path.write_text("10 20 30\n\nnot a number\nabc 5\n- 3\n.5x ignored\n3.5abc 7\n")

    assert stats.read_values([str(path)], 1, False) == [10.0, 0.5, 3.5]
    assert stats.read_values([str(path)], 2, False) == [20, 5, 3, 7]


def test_read_values_skips_comments_only_when_requested(stats, tmp_path):
    path = tmp_path / "comments.txt"
    path.write_text("  # 5 99\n7 8\n; 9 10\n")

    assert stats.read_values([str(path)], 2, True) == [8, 9]
    assert stats.read_values([str(path)], 2, False) == [5, 8, 9]


def test_read_values_handles_signed_and_exponent_numbers(stats, tmp_path):
    path = tmp_path / "numbers.txt"
    path.write_text("-2.5e3\n+.5\n1E-2\n+7\n")

    assert stats.read_values([str(path)], 1, False) == [-2500.0, 0.5, 0.01, 7.0]


def test_read_values_reads_multiple_files_in_order(stats, tmp_path):
    first = tmp_path / "first.txt"
    second = tmp_path / "second.txt"
    first.write_text("1\n2\n")
    second.write_text("3\n")

    assert stats.read_values([str(first), str(second)], 1, False) == [1.0, 2.0, 3.0]


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ([1, 4, 16], 4.0),
        ([2, 8], 4.0),
        ([0, 4, 16], 0.0),
        ([-4, -9], 6.0),
        ([-2, 4, 8], -4.0),
    ],
)
def test_geometric_mean(stats, values, expected):
    assert stats.geometric_mean(values) == pytest.approx(expected)


def test_geometric_mean_mixed_signs_with_even_count_is_nan(stats):
    assert math.isnan(stats.geometric_mean([-2, 8]))


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ([1, 2, 4], 12 / 7),
        ([2, 4], 8 / 3),
        ([0, 2, 4], 0.0),
    ],
)
def test_harmonic_mean(stats, values, expected):
    assert stats.harmonic_mean(values) == pytest.approx(expected)


def test_harmonic_mean_mixed_signs_cancel_to_nan(stats):
    assert math.isnan(stats.harmonic_mean([1, -1]))


def test_harmonic_mean_empty_is_nan(stats):
    assert math.isnan(stats.harmonic_mean([]))


@pytest.mark.parametrize(
    ("values", "median", "mode"),
    [
        ([1, 2, 3], 2, [1, 2, 3]),
        ([1, 2, 3, 4], 2.5, [1, 2, 3, 4]),
        ([2, 1, 2], 2, 2),
        ([2, 1, 2, 1], 1.5, [1, 2]),
    ],
)
def test_calculate_median_and_mode(stats, values, median, mode):
    result = stats.calculate(values)

    assert result["median"] == median
    assert result["mode"] == mode


def test_calculate_truncates_many_modes(stats):
    result = stats.calculate([float(value) for value in range(1, 12)])

    assert result["mode"] == [float(value) for value in range(1, 11)] + ["..."]


def test_calculate_summary_statistics(stats):
    result = stats.calculate([2, 4, 4, 4, 5, 5, 7, 9])

    assert result["avg"] == pytest.approx(5.0)
    assert result["stdev"] == pytest.approx(2.0)
    assert result["min"] == 2
    assert result["max"] == 9
    assert result["sum"] == 40


@settings(
    max_examples=100,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(st.lists(st.integers(min_value=1, max_value=10**6).map(float), min_size=1))
def test_calculate_invariants_for_positive_values(stats, values):
    result = stats.calculate(values)

    assert result["min"] <= result["avg"] <= result["max"]
    assert result["sum"] == math.fsum(values)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (2.0, "2"),
        (-0.0, "0"),
        (2.5, "2.5"),
        (math.inf, "inf"),
        (math.nan, "nan"),
    ],
)
def test_number_text(stats, value, expected):
    assert stats.number_text(value) == expected


@pytest.mark.parametrize(
    ("name", "value", "fixed", "expected"),
    [
        ("avg", 2.0, False, "2"),
        ("avg", 2.5, True, "2.500000"),
        ("min", 2.0, False, "2"),
        ("mode", 2.0, False, "2"),
        ("mode", [1.0, 2.0], False, "(1, 2)"),
        ("mode", [1.0, "..."], False, "(1, ...)"),
    ],
)
def test_stat_text(stats, name, value, fixed, expected):
    assert stats.stat_text(name, value, fixed) == expected


@pytest.mark.parametrize(
    ("overrides", "names", "implicit"),
    [
        ({}, None, True),
        ({"avg": True}, {"avg"}, False),
        ({"avg": True, "median": True}, {"avg", "median"}, False),
        ({"verbose": True}, None, True),
        ({"avg": True, "shell": True}, None, False),
        ({"sum": True}, {"sum"}, False),
        ({"sum": True, "median": True}, {"avg", "sum", "median"}, False),
        ({"avg": True, "plus": True}, {"avg", "stdev"}, False),
        ({"avg": True, "minus": True}, {"avg", "stdev"}, False),
    ],
)
def test_selected_stats(stats, make_args, overrides, names, implicit):
    selected, was_implicit = stats.selected_stats(make_args(**overrides))

    assert selected == (set(stats.STAT_NAMES) if names is None else names)
    assert was_implicit is implicit


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"delim": ","}, ","),
        ({"newline": True}, "\n"),
        ({"tab": True}, "\t"),
        ({"space": True}, " "),
        ({}, None),
        ({"delim": "|", "newline": True}, "|"),
    ],
)
def test_delimiter(stats, make_args, overrides, expected):
    assert stats.delimiter(make_args(**overrides)) == expected


@pytest.mark.parametrize(
    ("name", "value", "expected"),
    [
        ("avg", 2.0, "'2.000000'"),
        ("sum", 3.0, "'3'"),
        ("min", -1.5, "'-1.5'"),
        ("mode", [1.0, 2.0], "'(1, 2)'"),
    ],
)
def test_shell_value(stats, name, value, expected):
    assert stats.shell_value(name, value) == expected


def test_print_shell(stats, capsys):
    stats_values = {"avg": 2.0, "sum": 3.0}

    stats.print_shell(stats_values, ["avg", "sum"])

    assert capsys.readouterr().out.splitlines() == [
        "AVG='2.000000';",
        "SUM='3';",
        "export AVG SUM",
    ]


@pytest.mark.parametrize(("value", "expected"), [("1", 1), ("7", 7)])
def test_positive_int(stats, value, expected):
    assert stats.positive_int(value) == expected


@pytest.mark.parametrize("value", ["0", "-1"])
def test_positive_int_rejects_non_positive(stats, value):
    with pytest.raises(argparse.ArgumentTypeError):
        stats.positive_int(value)


def test_print_labeled(stats, capsys):
    stats.print_labeled(stats.calculate([1.0, 2.0, 3.0]), ["avg", "sum"])

    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("Arithmetic Mean:")
    assert lines[0].endswith("2.000000")
    assert lines[1].startswith("Sum:")
    assert lines[1].endswith("6")


def test_print_machine(stats, capsys):
    stats.print_machine(stats.calculate([1.0, 2.0, 3.0]), ["avg", "sum"], "|")

    assert capsys.readouterr().out == "2.000000|6\n"


def test_build_parser_defaults_and_options(stats):
    parser = stats.build_parser()

    defaults = parser.parse_args([])
    selected = parser.parse_args(["-k", "2", "--avg", "--plus", "-d", ","])

    assert defaults.key == 1
    assert defaults.avg is False
    assert defaults.delim is None
    assert selected.key == 2
    assert selected.avg is True
    assert selected.plus is True
    assert selected.delim == ","


@pytest.fixture
def number_file(tmp_path):
    path = tmp_path / "numbers.txt"
    path.write_text("1\n2\n3\n")
    return path


def test_main_implicit_output_is_labeled(stats, number_file, capsys):
    assert stats.main([str(number_file)]) == 0

    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("Arithmetic Mean:")
    assert lines[1].startswith("Median:")
    assert lines[-1].startswith("Sum:")


def test_main_explicit_output_is_unlabeled(stats, number_file, capsys):
    assert stats.main([str(number_file), "--avg"]) == 0

    assert capsys.readouterr().out == "2.000000\n"


def test_main_shell_output(stats, number_file, capsys):
    assert stats.main(["-b", str(number_file)]) == 0

    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "AVG='2.000000';"
    assert lines[-1] == "export AVG MED MODE GEO HAR STD MIN MAX SUM"


def test_main_machine_output_uses_delimiter(stats, number_file, capsys):
    assert stats.main(["-d", ",", str(number_file)]) == 0

    output = capsys.readouterr().out.strip()
    assert output.startswith("2.000000,2.000000,(1, 2, 3),")
    assert output.endswith(",6")


def test_main_newline_delimiter(stats, number_file, capsys):
    assert stats.main(["-n", str(number_file)]) == 0

    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == len(stats.STAT_NAMES)


def test_main_plus_and_minus(stats, number_file, capsys):
    expected_plus = f"{2 + math.sqrt(2 / 3):.6f}\n"
    expected_minus = f"{2 - math.sqrt(2 / 3):.6f}\n"

    assert stats.main([str(number_file), "--plus"]) == 0
    assert capsys.readouterr().out == expected_plus

    assert stats.main([str(number_file), "--minus"]) == 0
    assert capsys.readouterr().out == expected_minus


def test_main_rejects_plus_with_minus(stats, number_file):
    with pytest.raises(SystemExit):
        stats.main([str(number_file), "--plus", "--minus"])


def test_main_reports_empty_input(stats, tmp_path, capsys):
    path = tmp_path / "empty.txt"
    path.write_text("no numbers here\n")

    assert stats.main([str(path)]) == 1

    assert "no numeric values found" in capsys.readouterr().err
