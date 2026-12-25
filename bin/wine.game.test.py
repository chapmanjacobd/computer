#!/usr/bin/env python3
"""Tests for wine.game."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import sqlite3
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

SCRIPT = Path(__file__).with_name("wine.game")
LOADER = SourceFileLoader("wine_game", str(SCRIPT))
SPEC = importlib.util.spec_from_loader("wine_game", LOADER)
wg = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(wg)


def write_file(path: Path, content: bytes = b"x") -> Path:
    """Create a file, creating parent directories as needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def write_json(path: Path, data) -> Path:
    """Write JSON, creating parent directories as needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def make_launch(tmp_path: Path, args: list[str] | None = None) -> wg.Launch:
    """Build a Wine launch with a game inside a prefix."""
    prefix = tmp_path / "prefix"
    game_dir = prefix / "drive_c" / "Games" / "Demo"
    game_exe = write_file(game_dir / "Demo.exe")
    return wg.Launch(
        source="heroic",
        label='Heroic (sideload) "Demo"',
        kind="wine",
        runner="/bin/true",
        prefix=str(prefix),
        workdir=str(game_dir),
        env={"WINEPREFIX": str(prefix)},
        args=args or [],
        store="heroic/sideload",
        title="Demo",
        runner_label="Wine",
        game_exe=str(game_exe),
        install_dir=str(game_dir),
    )


def simple_launch(
    tmp_path: Path,
    name: str = "Game",
    *,
    title: str | None = None,
    store: str = "heroic/epic",
    source: str = "heroic",
    **overrides,
) -> wg.Launch:
    """Build a launch for selector and list tests."""
    install = tmp_path / name
    exe = write_file(install / f"{name}.exe")
    values = {
        "source": source,
        "label": f'{source} "{title or name}"',
        "kind": "wine",
        "runner": "/bin/true",
        "prefix": None,
        "workdir": str(install),
        "store": store,
        "title": title or name,
        "runner_label": "Wine",
        "game_exe": str(exe),
        "install_dir": str(install),
    }
    values.update(overrides)
    return wg.Launch(**values)


def removal_options(**overrides) -> SimpleNamespace:
    """Build the options namespace used by the remove functions."""
    values = {
        "dry_run": False,
        "yes": True,
        "keep_prefix": False,
        "keep_settings": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.fixture
def fake_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Point every launcher path at a throwaway home directory."""
    home = tmp_path / "home"
    heroic = home / ".config" / "heroic"
    lutris_config = home / ".config" / "lutris"
    lutris_data = home / ".local" / "share" / "lutris"
    for path in (
        heroic / "store",
        heroic / "GamesConfig",
        heroic / "fixes",
        heroic / "legendaryConfig" / "legendary",
        heroic / "gog_store",
        heroic / "nile_config" / "nile",
        heroic / "zoom_store",
        heroic / "sideload_apps",
        lutris_config / "games",
        lutris_data,
        home / "Games",
        home / "Desktop",
    ):
        path.mkdir(parents=True, exist_ok=True)

    installed = {
        "epic": heroic / "legendaryConfig" / "legendary" / "installed.json",
        "gog": heroic / "gog_store" / "installed.json",
        "amazon": heroic / "nile_config" / "nile" / "installed.json",
        "zoom": heroic / "zoom_store" / "installed.json",
        "sideload": heroic / "sideload_apps" / "library.json",
    }
    monkeypatch.setattr(wg, "HOME", home)
    monkeypatch.setattr(wg, "HEROIC_DIR", heroic)
    monkeypatch.setattr(wg, "LUTRIS_CONFIG", lutris_config)
    monkeypatch.setattr(wg, "LUTRIS_DATA", lutris_data)
    monkeypatch.setattr(wg, "HEROIC_STORE_INSTALLED", installed)
    monkeypatch.setattr(
        wg,
        "HEROIC_STORE_LIBRARY",
        {"amazon": heroic / "nile_config" / "nile" / "library.json"},
    )
    monkeypatch.setattr(wg, "HEROIC_HIDDEN_CONFIG", heroic / "store" / "config.json")
    monkeypatch.setattr(
        wg, "LUTRIS_UMU_GAMES", lutris_data / "umu-games" / "umu-games.json"
    )
    monkeypatch.setattr(wg, "GAMEMODERUN", None)
    monkeypatch.setattr(wg, "UMU_RUN", None)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local" / "share"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(home / ".cache"))
    monkeypatch.setenv("XDG_DESKTOP_DIR", str(home / "Desktop"))
    return SimpleNamespace(
        home=home,
        heroic=heroic,
        lutris_config=lutris_config,
        lutris_data=lutris_data,
        installed=installed,
    )


def set_heroic_settings(settings: dict, extra: dict | None = None) -> None:
    """Write Heroic's shared settings document."""
    document = {"settings": settings}
    if extra:
        document.update(extra)
    write_json(wg.HEROIC_HIDDEN_CONFIG, document)


def add_epic_game(app_name: str, **info) -> None:
    """Add one record to the epic installed-games file."""
    path = wg.HEROIC_STORE_INSTALLED["epic"]
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    data[app_name] = info
    write_json(path, data)


def add_game_config(app_name: str, config: dict) -> None:
    """Write a Heroic per-game config document."""
    write_json(wg.HEROIC_DIR / "GamesConfig" / f"{app_name}.json", {app_name: config})


def test_resolve_run_program_absolute(tmp_path):
    launch = make_launch(tmp_path)
    program = write_file(tmp_path / "Downloads" / "update.exe")

    assert Path(wg.resolve_run_program(str(program), launch)) == program.resolve()


def test_resolve_run_program_relative_to_game_directory(tmp_path, monkeypatch):
    launch = make_launch(tmp_path)
    program = write_file(Path(launch.install_dir) / "tools" / "alt.exe")
    monkeypatch.chdir(tmp_path)

    assert Path(wg.resolve_run_program("tools/alt.exe", launch)) == program.resolve()


def test_resolve_run_program_relative_to_prefix_drive_c(tmp_path, monkeypatch):
    launch = make_launch(tmp_path)
    program = write_file(Path(launch.prefix) / "drive_c" / "Tools" / "updater.exe")
    monkeypatch.chdir(tmp_path)

    assert (
        Path(wg.resolve_run_program("Tools/updater.exe", launch)) == program.resolve()
    )


def test_resolve_run_program_accepts_windows_separators(tmp_path, monkeypatch):
    launch = make_launch(tmp_path)
    program = write_file(Path(launch.install_dir) / "tools" / "alt.exe")
    monkeypatch.chdir(tmp_path)

    assert Path(wg.resolve_run_program(r"tools\alt.exe", launch)) == program.resolve()


def test_resolve_run_program_reports_missing(tmp_path):
    launch = make_launch(tmp_path)

    with pytest.raises(SystemExit):
        wg.resolve_run_program("missing-update.exe", launch)


def test_launch_command_skips_saved_game_args(tmp_path):
    launch = make_launch(tmp_path, args=["-saved"])

    command = launch.command(
        "alt.exe", ["-explicit"], gamemode=False, include_args=False
    )

    assert command == ["/bin/true", "alt.exe", "-explicit"]


def test_main_run_uses_matched_game_environment(tmp_path, monkeypatch, capsys):
    launch = make_launch(tmp_path, args=["-saved"])
    program = write_file(tmp_path / "Downloads" / "update.exe")
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])
    monkeypatch.setattr(wg, "GAMEMODERUN", None)

    code = wg.main(
        [
            "run",
            "--dry-run",
            "--no-gamemode",
            "--quiet",
            str(program),
            launch.game_exe,
            "-explicit",
        ]
    )

    assert code == 0
    out = capsys.readouterr().out
    assert str(program) in out
    assert "-explicit" in out
    assert "-saved" not in out


def test_main_run_requires_a_game_selector(tmp_path, monkeypatch):
    program = write_file(tmp_path / "Downloads" / "update.exe")
    monkeypatch.setattr(wg, "collect_launches", list)

    with pytest.raises(SystemExit):
        wg.main(["run", str(program)])


def test_main_rejects_the_old_run_flag(tmp_path, monkeypatch):
    launch = make_launch(tmp_path)
    program = write_file(tmp_path / "Downloads" / "update.exe")
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])

    with pytest.raises(SystemExit):
        wg.main(["--run", str(program), launch.game_exe])


def test_main_passes_run_game_argument_after_separator(tmp_path, monkeypatch, capsys):
    launch = make_launch(tmp_path)
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])
    monkeypatch.setattr(wg, "GAMEMODERUN", None)

    code = wg.main(
        [
            "--dry-run",
            "--no-gamemode",
            "--quiet",
            launch.game_exe,
            "--",
            "--run",
            "value",
        ]
    )

    assert code == 0
    assert "--run value" in capsys.readouterr().out


# --------------------------------------------------------------------------
# Pure path and environment helpers
# --------------------------------------------------------------------------


def test_env_set_replaces_a_differently_cased_key():
    env = {"Path": "old", "Other": "x"}

    wg.env_set(env, "PATH", "new")

    assert env == {"Other": "x", "PATH": "new"}


@pytest.mark.parametrize(
    "env,key,default,expected",
    [
        ({}, "MISSING", None, None),
        ({}, "MISSING", "fallback", "fallback"),
        ({"Foo": "bar"}, "fOo", None, "bar"),
        ({"foo": "bar"}, "OTHER", "fallback", "fallback"),
    ],
)
def test_env_get(env, key, default, expected):
    assert wg.env_get(env, key, default) == expected


@pytest.mark.parametrize(
    "store,store_name",
    [
        ("epic", "egs"),
        ("gog", "gog"),
        ("amazon", "amazon"),
        ("zoom", "zoomplatform"),
        ("steam", "none"),
        ("unknown", "none"),
    ],
)
def test_set_proton_game_id_for_each_store(store, store_name):
    env: dict[str, str] = {}

    wg.set_proton_game_id(env, store)

    assert env == {
        "STEAM_COMPAT_APP_ID": "0",
        "SteamAppId": "0",
        "STORE": store_name,
    }
    assert "SteamGameId" not in env


def test_set_proton_game_id_without_a_store_keeps_existing_values():
    env = {"STEAM_COMPAT_APP_ID": "42", "SteamAppId": "43"}

    wg.set_proton_game_id(env)

    assert env == {"STEAM_COMPAT_APP_ID": "42", "SteamAppId": "43"}
    assert "STORE" not in env


def test_set_proton_game_id_keeps_an_explicit_store():
    env = {"STORE": "custom"}

    wg.set_proton_game_id(env, "epic")

    assert env["STORE"] == "custom"


def test_expand_handles_shell_variables(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setattr(wg, "HOME", home)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("WINE_GAME_TEST_UNSET", raising=False)

    assert wg.expand("$HOME/games") == f"{home}/games"
    assert wg.expand("${HOME}/games") == f"{home}/games"
    assert wg.expand("$WINE_GAME_TEST_UNSET/games") == "$WINE_GAME_TEST_UNSET/games"
    assert wg.expand("plain/path") == "plain/path"
    assert wg.expand("~/games") == f"{home}/games"


def test_expand_uses_extra_mapping(tmp_path):
    assert wg.expand("$GAMEDIR/data", {"GAMEDIR": str(tmp_path)}) == str(
        tmp_path / "data"
    )


def test_under_and_same_path_handle_parents_and_siblings(tmp_path):
    root = tmp_path / "lib"
    game = root / "game"
    nested = game / "bin"
    sibling = root / "game-two"
    for path in (nested, sibling):
        path.mkdir(parents=True)

    assert wg.same_path(str(game), str(game))
    assert wg.under(str(nested), str(game))
    assert not wg.under(str(game), str(nested))
    assert not wg.under(str(sibling), str(game))
    assert not wg.under(str(game), str(sibling))
    assert not wg.under(None, str(game))
    assert not wg.under(str(game), None)


def test_under_follows_symlinks(tmp_path):
    game = tmp_path / "game"
    (game / "bin").mkdir(parents=True)
    link = tmp_path / "link"
    link.symlink_to(game)

    assert wg.same_path(str(link), str(game))
    assert wg.under(str(link / "bin"), str(game))
    assert wg.paths_overlap(str(link / "bin"), str(game))


def test_paths_overlap_for_equal_parent_child_and_siblings(tmp_path):
    root = tmp_path / "root"
    child = root / "child"
    sibling = tmp_path / "other"
    for path in (child, sibling):
        path.mkdir(parents=True)

    assert wg.paths_overlap(str(root), str(root))
    assert wg.paths_overlap(str(child), str(root))
    assert wg.paths_overlap(str(root), str(child))
    assert not wg.paths_overlap(str(child), str(sibling))
    assert not wg.paths_overlap(None, str(root))


@pytest.mark.parametrize(
    "exe,base,expected",
    [
        (None, "/base", None),
        ("", "/base", None),
        ("Game.exe", "/base", "/base/Game.exe"),
        (r"Binaries\Win64\Game.exe", "/base", "/base/Binaries/Win64/Game.exe"),
        ("C:Games/Game.exe", "/base", "/base/C:Games/Game.exe"),
        ("Binaries/Game.exe", None, "Binaries/Game.exe"),
    ],
)
def test_normalize_exe(exe, base, expected):
    assert wg.normalize_exe(exe, base) == expected


def test_normalize_exe_keeps_an_existing_absolute_path(tmp_path):
    exe = write_file(tmp_path / "Game.exe")

    assert wg.normalize_exe(str(exe), "/base") == str(exe)


def test_normalize_exe_strips_a_fake_absolute_launcher_path(tmp_path):
    assert wg.normalize_exe("/Binaries/Win64/Game.exe", str(tmp_path)) == str(
        tmp_path / "Binaries" / "Win64" / "Game.exe"
    )


@pytest.mark.parametrize(
    "value,base,expected",
    [
        (None, None, None),
        ("Game.exe", "/base", "/base/Game.exe"),
        ("/absolute/Game.exe", None, "/absolute/Game.exe"),
        ("$GAMEDIR/Game.exe", "/base", "/base/Game.exe"),
    ],
)
def test_normalized_abs(value, base, expected):
    assert wg.normalized_abs(value, base) == expected


def test_normalized_abs_handles_parent_components(tmp_path):
    base = tmp_path / "base"

    result = wg.normalized_abs("../outside/Game.exe", str(base))

    assert os.path.normpath(result) == str(tmp_path / "outside" / "Game.exe")


# --------------------------------------------------------------------------
# Runner and launcher discovery
# --------------------------------------------------------------------------


def test_system_wine_uses_which(monkeypatch):
    monkeypatch.setattr(
        wg.shutil, "which", lambda name: "/usr/bin/wine" if name == "wine" else None
    )

    assert wg.system_wine() == "/usr/bin/wine"

    monkeypatch.setattr(wg.shutil, "which", lambda name: None)
    assert wg.system_wine() is None


def test_steam_install_path_prefers_heroic_settings(fake_home):
    set_heroic_settings({"defaultSteamPath": str(fake_home.home / "steam")})

    assert wg.steam_install_path() == str(fake_home.home / "steam")


def test_steam_install_path_falls_back_to_the_default_location(fake_home):
    assert wg.steam_install_path() == str(
        fake_home.home / ".local" / "share" / ".steam" / "steam"
    )


def test_proton_data_path_accepts_a_pfx_directory():
    assert wg.proton_data_path("/games/Prefix/pfx") == "/games/Prefix"
    assert wg.proton_data_path("/games/Prefix") == "/games/Prefix"


def test_wine_prefix_path_prefers_a_nested_pfx(tmp_path):
    prefix = tmp_path / "Prefix"
    (prefix / "pfx").mkdir(parents=True)

    assert wg.wine_prefix_path(str(prefix)) == str(prefix / "pfx")
    assert wg.wine_prefix_path(str(tmp_path / "Plain")) == str(tmp_path / "Plain")


def test_proton_template_dir_defaults_to_default_pfx(tmp_path, monkeypatch):
    monkeypatch.setattr(wg.platform, "machine", lambda: "x86_64")

    assert wg.proton_template_dir(str(tmp_path / "Proton" / "proton")) == (
        tmp_path / "Proton" / "files" / "share" / "default_pfx"
    )


def test_proton_template_dir_uses_arm64_when_available(tmp_path, monkeypatch):
    root = tmp_path / "Proton"
    arm = root / "files" / "share" / "default_pfx_arm64"
    arm.mkdir(parents=True)
    monkeypatch.setattr(wg.platform, "machine", lambda: "aarch64")
    monkeypatch.setenv("PROTON_USE_ARM64", "1")

    assert wg.proton_template_dir(str(root / "proton")) == arm


def test_proton_template_dir_ignores_arm64_when_disabled(tmp_path, monkeypatch):
    root = tmp_path / "Proton"
    (root / "files" / "share" / "default_pfx_arm64").mkdir(parents=True)
    monkeypatch.setattr(wg.platform, "machine", lambda: "aarch64")
    monkeypatch.setenv("PROTON_USE_ARM64", "0")

    assert wg.proton_template_dir(str(root / "proton")) == (
        root / "files" / "share" / "default_pfx"
    )


def test_repair_proton_template_leaves_a_complete_template_alone(tmp_path, monkeypatch):
    runner = tmp_path / "Proton" / "proton"
    write_file(
        tmp_path / "Proton/files/share/default_pfx/drive_c/windows/system32/nvcuda.dll"
    )
    monkeypatch.setattr(
        wg.shutil, "which", lambda name: pytest.fail("helper should not be looked up")
    )

    wg.repair_proton_template(str(runner))


REPAIR_HELPER = """#!/bin/sh
mkdir -p "$1/files/share/default_pfx/drive_c/windows/system32"
printf x > "$1/files/share/default_pfx/drive_c/windows/system32/nvcuda.dll"
"""


def test_repair_proton_template_runs_the_helper(tmp_path, monkeypatch):
    runner = tmp_path / "Proton" / "proton"
    (runner.parent / "files" / "share" / "default_pfx").mkdir(parents=True)
    helper = write_file(tmp_path / "proton.repair", REPAIR_HELPER.encode())
    helper.chmod(0o755)
    sentinel = (
        runner.parent / "files/share/default_pfx/drive_c/windows/system32/nvcuda.dll"
    )

    monkeypatch.setattr(
        wg.shutil,
        "which",
        lambda name: str(helper) if name == "proton.repair" else None,
    )

    wg.repair_proton_template(str(runner))

    assert sentinel.read_text() == "x"


def test_repair_proton_template_uses_a_sibling_helper(tmp_path, monkeypatch):
    runner = tmp_path / "Proton" / "proton"
    (runner.parent / "files" / "share" / "default_pfx").mkdir(parents=True)
    helper = write_file(tmp_path / "proton.repair", REPAIR_HELPER.encode())
    helper.chmod(0o755)
    sentinel = (
        runner.parent / "files/share/default_pfx/drive_c/windows/system32/nvcuda.dll"
    )

    monkeypatch.setattr(wg, "__file__", str(tmp_path / "wine.game"))
    monkeypatch.setattr(wg.shutil, "which", lambda name: None)

    wg.repair_proton_template(str(runner))

    assert sentinel.read_text() == "x"


def test_repair_proton_template_stops_when_no_helper_exists(tmp_path, monkeypatch):
    runner = tmp_path / "Proton" / "proton"
    (runner.parent / "files" / "share" / "default_pfx").mkdir(parents=True)
    monkeypatch.setattr(wg, "__file__", str(tmp_path / "wine.game"))
    monkeypatch.setattr(wg.shutil, "which", lambda name: None)

    with pytest.raises(SystemExit):
        wg.repair_proton_template(str(runner))


def test_repair_proton_template_reports_a_helper_failure(tmp_path, monkeypatch):
    runner = tmp_path / "Proton" / "proton"
    (runner.parent / "files" / "share" / "default_pfx").mkdir(parents=True)
    helper = write_file(tmp_path / "proton.repair")
    monkeypatch.setattr(
        wg.shutil,
        "which",
        lambda name: str(helper) if name == "proton.repair" else None,
    )

    def fake_run(command, check):
        raise wg.subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(wg.subprocess, "run", fake_run)

    with pytest.raises(SystemExit):
        wg.repair_proton_template(str(runner))


def test_repair_proton_template_stops_when_the_helper_leaves_it_missing(
    tmp_path, monkeypatch
):
    runner = tmp_path / "Proton" / "proton"
    (runner.parent / "files" / "share" / "default_pfx").mkdir(parents=True)
    helper = write_file(tmp_path / "proton.repair")
    monkeypatch.setattr(
        wg.shutil,
        "which",
        lambda name: str(helper) if name == "proton.repair" else None,
    )
    monkeypatch.setattr(wg.subprocess, "run", lambda command, check: None)

    with pytest.raises(SystemExit):
        wg.repair_proton_template(str(runner))


def test_usable_runner(tmp_path, monkeypatch):
    existing = write_file(tmp_path / "wine")
    monkeypatch.setattr(
        wg.shutil, "which", lambda name: "/usr/bin/wine" if name == "wine" else None
    )

    assert not wg.usable_runner(None)
    assert not wg.usable_runner({})
    assert not wg.usable_runner({"bin": ""})
    assert wg.usable_runner({"bin": str(existing)})
    assert wg.usable_runner({"bin": "wine"})
    assert not wg.usable_runner({"bin": "missing-wine"})


def test_lutris_runner_root(fake_home):
    version = "wine-ge-9-1"
    runner = wg.LUTRIS_DATA / "runners" / "wine" / version
    runner.mkdir(parents=True)

    assert wg.lutris_runner_root(version) == runner
    assert wg.lutris_runner_root("missing") is None
    assert wg.lutris_runner_root(None) is None


@pytest.mark.parametrize("relative", ["bin/wine", "files/bin/wine", "bin-wow64/wine"])
def test_runner_bin_from_version(fake_home, relative):
    version = "wine-ge-9-1"
    runner = wg.LUTRIS_DATA / "runners" / "wine" / version
    binary = write_file(runner / relative)

    assert wg.runner_bin_from_version(version) == str(binary)


def test_runner_bin_from_version_without_a_binary(fake_home):
    runner = wg.LUTRIS_DATA / "runners" / "wine" / "wine-ge-9-1"
    runner.mkdir(parents=True)

    assert wg.runner_bin_from_version("wine-ge-9-1") is None
    assert wg.runner_bin_from_version("missing") is None
    assert wg.runner_bin_from_version(None) is None


def test_lutris_proton_dir(fake_home):
    version = "wine-ge-9-1"
    runner = wg.LUTRIS_DATA / "runners" / "wine" / version
    write_file(runner / "proton")

    assert wg.lutris_proton_dir(version) == str(runner)
    assert wg.lutris_proton_dir("missing") is None


def test_lutris_umu_id(fake_home):
    write_json(
        wg.LUTRIS_UMU_GAMES,
        [
            {"store": "gog", "appid": "123", "umu_id": "gog-123"},
            {"store": "humble", "appid": "9", "umu_id": "humble-9"},
            {"store": "gog", "appid": "456"},
            "not-a-record",
        ],
    )

    assert wg.lutris_umu_id("gog", "123") == "gog-123"
    assert wg.lutris_umu_id("GOG", 123) == "gog-123"
    assert wg.lutris_umu_id("humblebundle", "9") == "humble-9"
    assert wg.lutris_umu_id("gog", "456") == "umu-default"
    assert wg.lutris_umu_id("gog", "missing") == "umu-default"
    assert wg.lutris_umu_id(None, "123") == "umu-default"
    assert wg.lutris_umu_id("gog", None) == "umu-default"


def test_lutris_umu_id_without_a_database(fake_home):
    assert wg.lutris_umu_id("gog", "123") == "umu-default"

    write_json(wg.LUTRIS_UMU_GAMES, {"not": "a list"})
    assert wg.lutris_umu_id("gog", "123") == "umu-default"


def test_heroic_settings(fake_home):
    set_heroic_settings({"showFps": True})

    assert wg.heroic_settings() == {"showFps": True}

    write_json(wg.HEROIC_HIDDEN_CONFIG, {"settings": []})
    assert wg.heroic_settings() == {}

    write_file(wg.HEROIC_HIDDEN_CONFIG, b"not json")
    assert wg.heroic_settings() == {}


@pytest.mark.parametrize(
    "record,expected",
    [
        ({"app_name": "a"}, "a"),
        ({"appName": "b"}, "b"),
        ({"id": 3}, "3"),
        ({}, None),
    ],
)
def test_heroic_app_name(record, expected):
    assert wg.heroic_app_name(record) == expected


def test_heroic_records_for_an_electron_store_list():
    data = {"installed": [{"appName": "one"}, "junk", {"app_name": "two"}]}

    assert wg.heroic_records(data, "installed") == [
        {"appName": "one"},
        {"app_name": "two"},
    ]


def test_heroic_records_for_the_older_keyed_layout():
    data = {"one": {"title": "One"}, "metadata": "value"}

    assert wg.heroic_records(data, "installed") == [{"title": "One", "app_name": "one"}]


def test_heroic_records_for_a_top_level_list():
    assert wg.heroic_records([{"app_name": "one"}, "junk"], "installed") == [
        {"app_name": "one"}
    ]


def test_heroic_records_for_an_unknown_shape():
    assert wg.heroic_records("text", "installed") == []


def test_heroic_entries_reads_every_store(fake_home):
    write_json(wg.HEROIC_STORE_INSTALLED["epic"], {"epic1": {"title": "Epic"}})
    write_json(
        wg.HEROIC_STORE_INSTALLED["gog"],
        {"installed": [{"app_name": "gog1", "title": "GOG"}]},
    )
    write_json(
        wg.HEROIC_STORE_INSTALLED["zoom"],
        {"installed": [{"appName": "zoom1", "title": "Zoom"}]},
    )
    write_json(
        wg.HEROIC_STORE_INSTALLED["amazon"],
        {"installed": [{"app_name": "amz1", "path": str(fake_home.home / "amz")}]},
    )
    write_json(
        wg.HEROIC_STORE_LIBRARY["amazon"],
        [
            {
                "product": {
                    "app_name": "amz1",
                    "title": "Amazon",
                    "productDetail": {"title": "Amazon Detail"},
                }
            }
        ],
    )
    write_json(
        wg.HEROIC_STORE_INSTALLED["sideload"],
        {"games": [{"app_name": "side1", "title": "Side"}]},
    )

    entries = [(store, app_name, info) for store, app_name, info in wg.heroic_entries()]

    assert [store for store, _, _ in entries] == [
        "epic",
        "gog",
        "zoom",
        "amazon",
        "sideload",
    ]
    assert [app_name for _, app_name, _ in entries] == [
        "epic1",
        "gog1",
        "zoom1",
        "amz1",
        "side1",
    ]
    amazon = entries[3][2]
    assert amazon["title"] == "Amazon"
    assert amazon["install"]["install_path"] == str(fake_home.home / "amz")


def test_heroic_entries_skips_unreadable_stores(fake_home):
    write_json(
        wg.HEROIC_STORE_INSTALLED["gog"],
        {"installed": [{"title": "No app name"}]},
    )

    assert list(wg.heroic_entries()) == []


def test_heroic_install_info_from_the_install_record(tmp_path):
    install = tmp_path / "Game"
    info = {"install": {"install_path": str(install), "executable": "Game.exe"}}

    assert wg.heroic_install_info(info, {}) == (
        str(install),
        str(install / "Game.exe"),
    )


def test_heroic_install_info_from_folder_name(tmp_path):
    info = {"folder_name": "Game"}

    assert wg.heroic_install_info(info, {"defaultInstallPath": str(tmp_path)}) == (
        str(tmp_path / "Game"),
        None,
    )


def test_heroic_install_info_from_an_absolute_folder(tmp_path):
    info = {"folder_name": str(tmp_path / "Game")}

    assert wg.heroic_install_info(info, {"defaultInstallPath": "/ignored"}) == (
        str(tmp_path / "Game"),
        None,
    )


def test_heroic_install_info_with_only_an_executable(tmp_path):
    exe = write_file(tmp_path / "Game.exe")
    info = {"executable": str(exe)}

    assert wg.heroic_install_info(info, {}) == (None, str(exe))


def test_heroic_install_info_without_paths():
    assert wg.heroic_install_info({}, {}) == (None, None)


# --------------------------------------------------------------------------
# Heroic candidates
# --------------------------------------------------------------------------


def test_heroic_candidates_proton_game_with_prefix(fake_home):
    install = fake_home.home / "Games" / "Proton Game"
    write_file(install / "Game.exe")
    prefix = fake_home.home / "Games" / "Heroic" / "Prefixes" / "Proton Game"
    prefix.mkdir(parents=True)
    proton = write_file(fake_home.home / "runners" / "Proton 9" / "proton")
    add_epic_game(
        "app1",
        title="Proton Game",
        install={"install_path": str(install), "executable": "Game.exe"},
        launch_parameters='-windowed "--lang=en"',
    )
    add_game_config(
        "app1",
        {
            "wineVersion": {
                "bin": str(proton),
                "name": "Proton 9",
                "type": "proton",
            },
            "winePrefix": str(prefix),
        },
    )

    launches = wg.heroic_candidates()

    assert len(launches) == 1
    launch = launches[0]
    assert launch.source == "heroic"
    assert launch.store == "heroic/epic"
    assert launch.title == "Proton Game"
    assert launch.kind == "proton"
    assert launch.runner == str(proton)
    assert launch.runner_label == "Proton 9"
    assert launch.prefix == str(prefix)
    assert launch.workdir == str(install)
    assert launch.game_exe == str(install / "Game.exe")
    assert launch.install_dir == str(install)
    assert launch.args == ["-windowed", "--lang=en"]
    assert launch.notes == []
    assert launch.label == 'Heroic (epic) "Proton Game" [Proton 9]'
    assert launch.env["WINEPREFIX"] == str(prefix)
    assert launch.env["STEAM_COMPAT_DATA_PATH"] == str(prefix)
    assert launch.env["PROTONPATH"] == str(proton.parent)
    assert launch.env["SteamAppId"] == "0"
    assert launch.env["STORE"] == "egs"
    assert "SteamGameId" not in launch.env
    assert launch.env["STEAM_COMPAT_CLIENT_INSTALL_PATH"] == wg.steam_install_path()


def test_heroic_candidates_proton_without_a_prefix_uses_system_wine(
    fake_home, monkeypatch
):
    install = fake_home.home / "Games" / "Game"
    write_file(install / "Game.exe")
    proton = write_file(fake_home.home / "runners" / "Proton" / "proton")
    add_epic_game(
        "app1",
        title="Game",
        install={"install_path": str(install), "executable": "Game.exe"},
    )
    add_game_config(
        "app1",
        {"wineVersion": {"bin": str(proton), "name": "Proton", "type": "proton"}},
    )
    monkeypatch.setattr(wg, "system_wine", lambda: "/usr/bin/wine")

    launch = wg.heroic_candidates()[0]

    assert launch.kind == "wine"
    assert launch.runner == "/usr/bin/wine"
    assert launch.runner_label == "system Wine"
    assert launch.notes == ["Proton runner has no prefix configured; using system Wine"]
    assert "PROTONPATH" not in launch.env


def test_heroic_candidates_wine_game_with_a_per_game_runner(fake_home):
    install = fake_home.home / "Games" / "Game"
    write_file(install / "Game.exe")
    prefix = fake_home.home / "Games" / "Prefixes" / "Game"
    prefix.mkdir(parents=True)
    wine = write_file(fake_home.home / "runners" / "Wine-GE" / "bin" / "wine")
    add_epic_game(
        "app1",
        title="Game",
        install={"install_path": str(install), "executable": "Game.exe"},
    )
    add_game_config(
        "app1",
        {
            "wineVersion": {"bin": str(wine), "name": "Wine-GE", "type": "wine"},
            "winePrefix": str(prefix),
        },
    )

    launch = wg.heroic_candidates()[0]

    assert launch.kind == "wine"
    assert launch.runner == str(wine)
    assert launch.runner_label == "Wine-GE"
    assert launch.prefix == str(prefix)
    assert launch.env["WINEPREFIX"] == str(prefix)
    assert launch.env["WINEDLLOVERRIDES"] == "winemenubuilder.exe=d"


def test_heroic_candidates_missing_runner_falls_back_to_the_global_one(fake_home):
    install = fake_home.home / "Games" / "Game"
    write_file(install / "Game.exe")
    prefix = fake_home.home / "Games" / "Prefixes" / "Game"
    prefix.mkdir(parents=True)
    global_wine = write_file(fake_home.home / "runners" / "Global" / "bin" / "wine")
    set_heroic_settings(
        {
            "wineVersion": {
                "bin": str(global_wine),
                "name": "Global Wine",
                "type": "wine",
            }
        }
    )
    add_epic_game(
        "app1",
        title="Game",
        install={"install_path": str(install), "executable": "Game.exe"},
    )
    add_game_config(
        "app1",
        {
            "wineVersion": {
                "bin": str(fake_home.home / "missing-wine"),
                "name": "Broken Wine",
                "type": "wine",
            },
            "winePrefix": str(prefix),
        },
    )

    launch = wg.heroic_candidates()[0]

    assert launch.runner == str(global_wine)
    assert launch.runner_label == "Global Wine"
    assert launch.notes == [
        "per-game runner Broken Wine is missing; using global Global Wine"
    ]
    assert launch.label == 'Heroic (epic) "Game" [Global Wine]'


def test_heroic_candidates_user_options_and_wrappers(fake_home, monkeypatch):
    install = fake_home.home / "Games" / "Game"
    write_file(install / "Game.exe")
    prefix = fake_home.home / "Games" / "Prefixes" / "Game"
    prefix.mkdir(parents=True)
    wine = write_file(fake_home.home / "runners" / "Wine" / "bin" / "wine")
    monkeypatch.setattr(
        wg.shutil,
        "which",
        lambda name: "/usr/bin/mangohud" if name == "mangohud" else None,
    )
    add_epic_game(
        "app1",
        title="Game",
        install={"install_path": str(install), "executable": "Game.exe"},
        launch_parameters="-windowed --quality high",
    )
    add_game_config(
        "app1",
        {
            "wineVersion": {"bin": str(wine), "name": "Wine", "type": "wine"},
            "winePrefix": str(prefix),
            "enviromentOptions": [
                {"key": "FOO", "value": "$GAMEDIR/foo"},
                "BAR=baz",
                {"key": "", "value": "ignored"},
                {"novalue": True},
            ],
            "wrapperOptions": [
                {"exe": "mangohud", "args": "--dlsym"},
                "gamescope -f",
            ],
            "showMangohud": True,
            "enableEsync": True,
            "enableFsync": True,
            "enableMsync": True,
            "enableWineWayland": True,
            "enableHDR": True,
            "enableWoW64": True,
            "showFps": True,
            "enableDXVKFpsLimit": True,
            "DXVKFpsCap": 60,
        },
    )

    launch = wg.heroic_candidates()[0]

    assert launch.env["FOO"] == str(install / "foo")
    assert launch.env["BAR"] == "baz"
    assert launch.env["WINEESYNC"] == "1"
    assert launch.env["WINEFSYNC"] == "1"
    assert launch.env["WINEMSYNC"] == "1"
    assert launch.env["DISPLAY"] == ""
    assert launch.env["DXVK_HDR"] == "1"
    assert launch.env["DXVK_HUD"] == "fps"
    assert launch.env["DXVK_FRAME_RATE"] == "60"
    assert "PROTON_USE_WOW64" not in launch.env
    assert launch.wrappers == [
        ["mangohud"],
        ["mangohud", "--dlsym"],
        ["gamescope", "-f"],
    ]
    assert launch.args == ["-windowed", "--quality", "high"]


def test_heroic_candidates_proton_toggles(fake_home):
    install = fake_home.home / "Games" / "Game"
    write_file(install / "Game.exe")
    prefix = fake_home.home / "Games" / "Prefixes" / "Game"
    prefix.mkdir(parents=True)
    proton = write_file(fake_home.home / "runners" / "Proton" / "proton")
    add_epic_game(
        "app1",
        title="Game",
        install={"install_path": str(install), "executable": "Game.exe"},
    )
    add_game_config(
        "app1",
        {
            "wineVersion": {"bin": str(proton), "name": "Proton", "type": "proton"},
            "winePrefix": str(prefix),
            "enableEsync": False,
            "enableFsync": False,
            "enableWineWayland": True,
            "enableHDR": True,
            "enableWoW64": True,
        },
    )

    launch = wg.heroic_candidates()[0]

    assert launch.env["PROTON_NO_ESYNC"] == "1"
    assert launch.env["PROTON_NO_FSYNC"] == "1"
    assert launch.env["PROTON_ENABLE_WAYLAND"] == "1"
    assert launch.env["PROTON_ENABLE_HDR"] == "1"
    assert launch.env["PROTON_USE_WOW64"] == "1"


def test_heroic_candidates_skips_dlc_entries_without_a_config(fake_home):
    install = fake_home.home / "Games" / "Game"
    write_file(install / "Game.exe")
    stub_dir = fake_home.home / "Games" / "Stub"
    stub_dir.mkdir(parents=True)
    add_epic_game(
        "dlc",
        title="DLC",
        install={"install_path": str(stub_dir)},
    )

    assert wg.heroic_candidates() == []


def test_heroic_candidates_keeps_dlc_entries_with_a_config(fake_home):
    stub_dir = fake_home.home / "Games" / "Stub"
    stub_dir.mkdir(parents=True)
    prefix = fake_home.home / "Games" / "Prefixes" / "Stub"
    prefix.mkdir(parents=True)
    add_epic_game("stub", title="Stub", install={"install_path": str(stub_dir)})
    add_game_config("stub", {"winePrefix": str(prefix)})

    launch = wg.heroic_candidates()[0]

    assert launch.game_exe is None
    assert launch.workdir == str(stub_dir)
    assert launch.prefix == str(prefix)


def test_heroic_candidates_uses_the_executable_parent_when_the_install_is_missing(
    fake_home,
):
    missing = fake_home.home / "Games" / "Missing"
    add_epic_game(
        "app1",
        title="Missing",
        install={"install_path": str(missing), "executable": "Game.exe"},
    )

    launch = wg.heroic_candidates()[0]

    assert launch.install_dir == str(missing)
    assert launch.game_exe == str(missing / "Game.exe")
    assert launch.workdir == str(missing)


# --------------------------------------------------------------------------
# Safe removal
# --------------------------------------------------------------------------


def test_protected_path_for_root_and_home(fake_home):
    assert wg.protected_path("/")
    assert wg.protected_path(str(fake_home.home))
    assert wg.protected_path(str(fake_home.home.parent))


def test_protected_path_for_a_mount_point(tmp_path, monkeypatch):
    mount = tmp_path / "mnt"
    mount.mkdir()
    monkeypatch.setattr(wg.os.path, "ismount", lambda path: Path(path) == mount)

    assert wg.protected_path(str(mount))


def test_protected_path_for_a_system_root(tmp_path, monkeypatch):
    system = tmp_path / "system"
    (system / "bin").mkdir(parents=True)
    monkeypatch.setattr(wg, "SYSTEM_ROOTS", (str(system), "/usr"))

    assert wg.protected_path(str(system / "bin"))
    assert wg.protected_path("/usr")
    assert wg.protected_path("/usr/bin")


def test_protected_path_for_launcher_directories(fake_home):
    assert wg.protected_path(str(fake_home.heroic))
    assert wg.protected_path(str(fake_home.heroic / "store"))
    assert wg.protected_path(str(fake_home.lutris_config))
    assert wg.protected_path(str(fake_home.lutris_data))


@pytest.mark.parametrize(
    "relative",
    [
        ".wine",
        ".local",
        ".config",
        ".steam",
        "Games",
        "Desktop",
        "Documents",
        "Downloads",
        "Pictures",
        "Videos",
        "Music",
    ],
)
def test_protected_path_for_common_home_directories(fake_home, relative):
    (fake_home.home / relative).mkdir(parents=True, exist_ok=True)

    assert wg.protected_path(str(fake_home.home / relative))


def test_protected_path_for_a_normal_game_directory(fake_home):
    game = fake_home.home / "Games" / "Hades"

    assert not wg.protected_path(str(game))


def make_prefix_launch(
    prefix: Path,
    install_dir: Path,
    *,
    source: str = "heroic",
    **overrides,
) -> wg.Launch:
    """Build a launch with the given prefix and install directory."""
    values = {
        "source": source,
        "label": 'Heroic (epic) "Game"',
        "kind": "wine",
        "runner": "/bin/true",
        "prefix": str(prefix),
        "workdir": str(install_dir),
        "store": "heroic/epic",
        "title": "Game",
        "install_dir": str(install_dir),
    }
    values.update(overrides)
    return wg.Launch(**values)


def test_removable_install_dir_allows_a_normal_game_directory(tmp_path):
    install = tmp_path / "game"
    install.mkdir()
    launch = make_prefix_launch(tmp_path / "prefix", install)

    assert wg.removable_install_dir(launch, [launch], {}) == str(install.resolve())


def test_removable_install_dir_rejects_a_symlink(tmp_path):
    install = tmp_path / "game"
    install.mkdir()
    link = tmp_path / "link"
    link.symlink_to(install)
    launch = make_prefix_launch(tmp_path / "prefix", link)

    assert wg.removable_install_dir(launch, [launch], {}) is None


def test_removable_install_dir_rejects_a_missing_directory(tmp_path):
    launch = make_prefix_launch(tmp_path / "prefix", tmp_path / "missing")

    assert wg.removable_install_dir(launch, [launch], {}) is None


def test_removable_install_dir_rejects_the_default_install_root(tmp_path):
    install = tmp_path / "library"
    install.mkdir()
    launch = make_prefix_launch(tmp_path / "prefix", install)

    assert (
        wg.removable_install_dir(launch, [launch], {"defaultInstallPath": str(install)})
        is None
    )


def test_removable_install_dir_rejects_a_protected_path(fake_home):
    launcher_launch = make_prefix_launch(
        fake_home.home / "prefix", fake_home.home / "Games"
    )

    assert wg.removable_install_dir(launcher_launch, [launcher_launch], {}) is None


def test_removable_install_dir_rejects_an_install_shared_with_another_launch(
    tmp_path,
):
    install = tmp_path / "game"
    install.mkdir()
    launch = make_prefix_launch(tmp_path / "prefix", install)
    other = make_prefix_launch(tmp_path / "other-prefix", install)

    assert wg.removable_install_dir(launch, [launch, other], {}) is None


def test_removable_install_dir_rejects_a_directory_containing_another_game(
    tmp_path,
):
    install = tmp_path / "game"
    nested = install / "nested"
    nested.mkdir(parents=True)
    launch = make_prefix_launch(tmp_path / "prefix", install)
    other = make_prefix_launch(tmp_path / "other-prefix", nested)

    assert wg.removable_install_dir(launch, [launch, other], {}) is None


@pytest.mark.parametrize(
    "prefix,install,expected",
    [
        ("same", "same", True),
        ("prefix/child", "prefix", True),
        ("prefix", "prefix/child", False),
        ("left", "right", False),
    ],
)
def test_prefix_removed_with_install(tmp_path, prefix, install, expected):
    launch = make_prefix_launch(
        tmp_path / prefix.replace("/", "-"), tmp_path / install.replace("/", "-")
    )
    launch.prefix = str(tmp_path / prefix)
    install_dir = str(tmp_path / install)

    assert wg.prefix_removed_with_install(launch, install_dir) is expected


def test_prefix_removed_with_install_without_paths(tmp_path):
    launch = make_prefix_launch(tmp_path / "prefix", tmp_path / "game")

    assert not wg.prefix_removed_with_install(launch, None)
    launch.prefix = None
    assert not wg.prefix_removed_with_install(launch, str(tmp_path))


def test_removable_prefix_with_drive_c(fake_home):
    install = fake_home.home / "Games" / "Game"
    install.mkdir()
    prefix = install / "prefix"
    (prefix / "drive_c").mkdir(parents=True)
    launch = make_prefix_launch(prefix, install)

    assert wg.removable_prefix(launch, [launch], {}) == str(prefix.resolve())


def test_removable_prefix_with_pfx(fake_home):
    install = fake_home.home / "Games" / "Game"
    install.mkdir()
    prefix = fake_home.home / "Games" / "Heroic" / "Prefixes" / "Game"
    (prefix / "pfx").mkdir(parents=True)
    launch = make_prefix_launch(prefix, install)

    assert wg.removable_prefix(launch, [launch], {}) == str(prefix.resolve())


def test_removable_prefix_rejects_a_shared_prefix(fake_home):
    install = fake_home.home / "Games" / "Game"
    install.mkdir()
    prefix = fake_home.home / "Games" / "Heroic" / "Prefixes" / "Game"
    (prefix / "drive_c").mkdir(parents=True)
    launch = make_prefix_launch(prefix, install)
    other = make_prefix_launch(prefix, fake_home.home / "Games" / "Other")

    assert wg.removable_prefix(launch, [launch, other], {}) is None


def test_removable_prefix_rejects_a_prefix_containing_another_install(fake_home):
    install = fake_home.home / "Games" / "Game"
    install.mkdir()
    prefix = fake_home.home / "Games" / "Heroic" / "Prefixes" / "Game"
    (prefix / "drive_c").mkdir(parents=True)
    other_install = prefix / "drive_c" / "Other"
    other_install.mkdir()
    launch = make_prefix_launch(prefix, install)
    other = make_prefix_launch(fake_home.home / "OtherPrefix", other_install)

    assert wg.removable_prefix(launch, [launch, other], {}) is None


@pytest.mark.parametrize(
    "key",
    ["defaultInstallPath", "defaultWinePrefix", "winePrefix", "sharedWinePrefix"],
)
def test_removable_prefix_rejects_a_launcher_default(fake_home, key):
    install = fake_home.home / "Games" / "Game"
    install.mkdir()
    prefix = fake_home.home / "Games" / "Heroic" / "Prefixes" / "Game"
    (prefix / "drive_c").mkdir(parents=True)
    launch = make_prefix_launch(prefix, install)

    assert wg.removable_prefix(launch, [launch], {key: str(prefix)}) is None


@pytest.mark.parametrize("name", ["default", "shared"])
def test_removable_prefix_rejects_the_heroic_default_prefix(fake_home, name):
    install = fake_home.home / "Games" / "Game"
    install.mkdir()
    prefix = fake_home.home / "Games" / "Heroic" / "Prefixes" / name
    (prefix / "drive_c").mkdir(parents=True)
    launch = make_prefix_launch(prefix, install)

    assert wg.removable_prefix(launch, [launch], {}) is None


def test_removable_prefix_rejects_a_non_prefix_directory(fake_home):
    install = fake_home.home / "Games" / "Game"
    install.mkdir()
    prefix = fake_home.home / "Games" / "Heroic" / "Prefixes" / "Game"
    prefix.mkdir(parents=True)
    write_file(prefix / "notes.txt")
    launch = make_prefix_launch(prefix, install)

    assert wg.removable_prefix(launch, [launch], {}) is None


def test_removable_prefix_rejects_an_empty_directory(tmp_path):
    install = tmp_path / "game"
    install.mkdir()
    prefix = tmp_path / "empty"
    prefix.mkdir()
    launch = make_prefix_launch(prefix, install)

    assert wg.removable_prefix(launch, [launch], {}) is None


def test_removable_prefix_rejects_an_unrelated_directory(tmp_path):
    install = tmp_path / "game"
    install.mkdir()
    prefix = tmp_path / "outside"
    (prefix / "drive_c").mkdir(parents=True)
    launch = make_prefix_launch(prefix, install)

    assert wg.removable_prefix(launch, [launch], {}) is None


def test_removable_prefix_rejects_a_symlink(fake_home):
    install = fake_home.home / "Games" / "Game"
    install.mkdir()
    target = fake_home.home / "Games" / "Heroic" / "Prefixes" / "Real"
    (target / "drive_c").mkdir(parents=True)
    prefix = fake_home.home / "Games" / "Heroic" / "Prefixes" / "Link"
    prefix.symlink_to(target)
    launch = make_prefix_launch(prefix, install)

    assert wg.removable_prefix(launch, [launch], {}) is None


def test_removable_prefix_rejects_a_protected_prefix(fake_home):
    launch = make_prefix_launch(fake_home.home / "Games", fake_home.home / "Games")

    assert wg.removable_prefix(launch, [launch], {}) is None


def test_remove_files(tmp_path):
    existing = write_file(tmp_path / "existing.json")
    missing = tmp_path / "missing.json"
    directory = tmp_path / "directory"
    directory.mkdir()

    failures = wg.remove_files([existing, missing, directory])

    assert not existing.exists()
    assert not missing.exists()
    assert len(failures) == 1 and str(directory) in failures[0]


def make_heroic_removal_game(
    fake_home: SimpleNamespace, app_name: str = "app1", title: str = "Demo"
):
    """Build a Heroic launch plus the files --rm is expected to touch."""
    install = fake_home.home / "Games" / title
    exe = write_file(install / "Game.exe")
    prefix = fake_home.home / "Games" / "Heroic" / "Prefixes" / title
    (prefix / "drive_c").mkdir(parents=True)
    settings_paths = wg.heroic_settings_paths(app_name, "epic")
    for path in settings_paths:
        write_file(path)
    write_json(
        wg.HEROIC_STORE_INSTALLED["epic"],
        {app_name: {"title": title}, "keep": {"title": "Keep"}},
    )
    write_json(
        wg.HEROIC_HIDDEN_CONFIG,
        {"games": {"hidden": [{"appName": "keep", "title": "Keep"}]}},
    )
    launch = wg.Launch(
        source="heroic",
        label=f'Heroic (epic) "{title}"',
        kind="wine",
        runner="/bin/true",
        prefix=str(prefix),
        workdir=str(install),
        store="heroic/epic",
        title=title,
        runner_label="Wine",
        game_exe=str(exe),
        install_dir=str(install),
        app_name=app_name,
    )
    return launch, install, prefix, settings_paths


def test_remove_heroic_game_requires_heroic_launch(fake_home):
    launch = make_prefix_launch(fake_home.home / "prefix", fake_home.home / "game")

    with pytest.raises(SystemExit):
        wg.remove_heroic_game(launch, [launch], removal_options())


def test_remove_heroic_game_requires_an_app_name(fake_home):
    launch, _, _, _ = make_heroic_removal_game(fake_home)
    launch.app_name = ""

    with pytest.raises(SystemExit):
        wg.remove_heroic_game(launch, [launch], removal_options())


def test_remove_heroic_game_dry_run_changes_nothing(fake_home, monkeypatch, capsys):
    launch, install, prefix, settings_paths = make_heroic_removal_game(fake_home)
    monkeypatch.setattr(wg, "heroic_running", lambda: False)

    code = wg.remove_heroic_game(
        launch, [launch], removal_options(dry_run=True, yes=True)
    )

    assert code == 0
    assert "would uninstall heroic/epic" in capsys.readouterr().err
    assert install.is_dir()
    assert prefix.is_dir()
    assert all(path.exists() for path in settings_paths)
    installed = json.loads(
        wg.HEROIC_STORE_INSTALLED["epic"].read_text(encoding="utf-8")
    )
    assert set(installed) == {"app1", "keep"}


def test_remove_heroic_game_removes_settings_install_and_prefix(
    fake_home, monkeypatch, capsys
):
    launch, install, prefix, settings_paths = make_heroic_removal_game(fake_home)
    monkeypatch.setattr(wg, "heroic_running", lambda: False)

    code = wg.remove_heroic_game(launch, [launch], removal_options())

    assert code == 0
    err = capsys.readouterr().err
    assert "uninstall heroic/epic" in err
    assert not install.exists()
    assert not prefix.exists()
    assert all(not path.exists() for path in settings_paths)
    installed = json.loads(
        wg.HEROIC_STORE_INSTALLED["epic"].read_text(encoding="utf-8")
    )
    assert installed == {"keep": {"title": "Keep"}}
    hidden = json.loads(wg.HEROIC_HIDDEN_CONFIG.read_text(encoding="utf-8"))
    assert hidden["games"]["hidden"] == [
        {"appName": "keep", "title": "Keep"},
        {"appName": "app1", "title": "Demo"},
    ]


def test_remove_heroic_game_keeps_the_prefix(fake_home, monkeypatch):
    launch, install, prefix, settings_paths = make_heroic_removal_game(fake_home)
    monkeypatch.setattr(wg, "heroic_running", lambda: False)

    assert (
        wg.remove_heroic_game(launch, [launch], removal_options(keep_prefix=True)) == 0
    )

    assert not install.exists()
    assert prefix.is_dir()
    assert all(not path.exists() for path in settings_paths)


def test_remove_heroic_game_keeps_the_settings(fake_home, monkeypatch):
    launch, install, prefix, settings_paths = make_heroic_removal_game(fake_home)
    monkeypatch.setattr(wg, "heroic_running", lambda: False)

    assert (
        wg.remove_heroic_game(launch, [launch], removal_options(keep_settings=True))
        == 0
    )

    assert not install.exists()
    assert not prefix.exists()
    assert all(path.exists() for path in settings_paths)


def test_remove_heroic_game_keeps_prefix_and_settings(fake_home, monkeypatch):
    launch, install, prefix, settings_paths = make_heroic_removal_game(fake_home)
    monkeypatch.setattr(wg, "heroic_running", lambda: False)

    assert (
        wg.remove_heroic_game(
            launch,
            [launch],
            removal_options(keep_prefix=True, keep_settings=True),
        )
        == 0
    )

    assert not install.exists()
    assert prefix.is_dir()
    assert all(path.exists() for path in settings_paths)


def test_remove_heroic_game_keeps_a_shared_install(fake_home, monkeypatch, capsys):
    launch, install, prefix, settings_paths = make_heroic_removal_game(fake_home)
    other = make_prefix_launch(
        fake_home.home / "other-prefix", install, source="lutris"
    )
    monkeypatch.setattr(wg, "heroic_running", lambda: False)

    assert wg.remove_heroic_game(launch, [launch, other], removal_options()) == 0

    assert install.is_dir()
    assert not prefix.exists()
    assert all(not path.exists() for path in settings_paths)
    assert "Keep" in capsys.readouterr().err


def test_remove_heroic_game_keeps_a_shared_prefix(fake_home, monkeypatch):
    launch, install, prefix, _ = make_heroic_removal_game(fake_home)
    other = make_prefix_launch(
        prefix, fake_home.home / "Games" / "Other", source="lutris"
    )
    monkeypatch.setattr(wg, "heroic_running", lambda: False)

    assert wg.remove_heroic_game(launch, [launch, other], removal_options()) == 0

    assert not install.exists()
    assert prefix.is_dir()


def test_remove_heroic_game_keeps_an_install_that_contains_another_game(
    fake_home, monkeypatch
):
    launch, install, prefix, _ = make_heroic_removal_game(fake_home)
    nested = install / "nested"
    nested.mkdir()
    other = make_prefix_launch(fake_home.home / "other-prefix", nested, source="lutris")
    monkeypatch.setattr(wg, "heroic_running", lambda: False)

    assert wg.remove_heroic_game(launch, [launch, other], removal_options()) == 0

    assert install.is_dir()
    assert not prefix.exists()


def test_remove_heroic_game_keeps_the_install_with_keep_prefix_when_paths_overlap(
    fake_home, monkeypatch, capsys
):
    launch, install, _prefix, _ = make_heroic_removal_game(fake_home)
    launch.prefix = str(install)
    monkeypatch.setattr(wg, "heroic_running", lambda: False)

    assert (
        wg.remove_heroic_game(launch, [launch], removal_options(keep_prefix=True)) == 0
    )

    assert install.is_dir()
    assert "Keep" in capsys.readouterr().err


def test_remove_heroic_game_reports_a_failed_settings_removal_but_finishes(
    fake_home, monkeypatch, capsys
):
    launch, install, prefix, settings_paths = make_heroic_removal_game(fake_home)
    settings_paths[0].unlink()
    settings_paths[0].mkdir()
    monkeypatch.setattr(wg, "heroic_running", lambda: False)

    code = wg.remove_heroic_game(launch, [launch], removal_options())

    assert code == 1
    err = capsys.readouterr().err
    assert "could not remove" in err
    assert not install.exists()
    assert not prefix.exists()
    installed = json.loads(
        wg.HEROIC_STORE_INSTALLED["epic"].read_text(encoding="utf-8")
    )
    assert installed == {"keep": {"title": "Keep"}}
    hidden = json.loads(wg.HEROIC_HIDDEN_CONFIG.read_text(encoding="utf-8"))
    assert {"appName": "app1", "title": "Demo"} in hidden["games"]["hidden"]


def test_remove_heroic_game_without_an_installed_entry(fake_home, monkeypatch, capsys):
    launch, _, _, _ = make_heroic_removal_game(fake_home)
    write_json(wg.HEROIC_STORE_INSTALLED["epic"], {"keep": {"title": "Keep"}})
    monkeypatch.setattr(wg, "heroic_running", lambda: False)

    assert wg.remove_heroic_game(launch, [launch], removal_options()) == 0

    assert "no installed entry for app1" in capsys.readouterr().err
    hidden = json.loads(wg.HEROIC_HIDDEN_CONFIG.read_text(encoding="utf-8"))
    assert {"appName": "app1", "title": "Demo"} in hidden["games"]["hidden"]


def test_remove_heroic_game_refuses_without_confirmation(fake_home, monkeypatch):
    launch, install, prefix, _ = make_heroic_removal_game(fake_home)
    monkeypatch.setattr(wg, "heroic_running", lambda: False)
    monkeypatch.setattr(wg.sys.stdin, "isatty", lambda: False)

    assert wg.remove_heroic_game(launch, [launch], removal_options(yes=False)) == 1

    assert install.is_dir()
    assert prefix.is_dir()


def test_remove_heroic_game_warns_when_heroic_is_running(
    fake_home, monkeypatch, capsys
):
    launch, _, _, _ = make_heroic_removal_game(fake_home)
    monkeypatch.setattr(wg, "heroic_running", lambda: True)

    assert wg.remove_heroic_game(launch, [launch], removal_options()) == 0

    assert "Heroic is running" in capsys.readouterr().err


def write_lutris_database(rows: list[tuple[int, str]]) -> None:
    """Create a minimal Lutris database with the given game rows."""
    database = wg.LUTRIS_DATA / "pga.db"
    database.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(database) as connection:
        connection.execute(
            "create table games "
            "(id integer primary key, name text, installed integer, runner text)"
        )
        connection.executemany(
            "insert into games(id, name, installed, runner) values (?, ?, 1, 'wine')",
            rows,
        )
        connection.commit()


def make_lutris_removal_game(fake_home: SimpleNamespace):
    """Build a Lutris launch plus the files --rm is expected to touch."""
    install = fake_home.home / "Games" / "Lutris Game"
    exe = write_file(install / "Game.exe")
    prefix = fake_home.home / "Games" / "Prefixes" / "Lutris Game"
    (prefix / "drive_c").mkdir(parents=True)
    configpath = "lutris-game"
    settings_path = wg.LUTRIS_CONFIG / "games" / f"{configpath}.yml"
    write_file(settings_path)
    launch = wg.Launch(
        source="lutris",
        label='Lutris "Lutris Game"',
        kind="wine",
        runner="/bin/true",
        prefix=str(prefix),
        workdir=str(install),
        store="lutris",
        title="Lutris Game",
        runner_label="Wine",
        game_exe=str(exe),
        install_dir=str(install),
        lutris_id=1,
        lutris_slug=configpath,
        lutris_configpath=configpath,
    )
    shortcut_paths = wg.lutris_shortcut_paths(launch)
    for path in shortcut_paths:
        write_file(path)
    cache = wg.lutris_path_cache_path()
    write_json(cache, {"1": str(install), "2": "/keep/me"})
    write_lutris_database([(1, "Lutris Game"), (2, "Keep")])
    return launch, install, prefix, settings_path, shortcut_paths, cache


def test_remove_lutris_game_requires_an_id(fake_home):
    launch = make_prefix_launch(fake_home.home / "prefix", fake_home.home / "game")
    launch.source = "lutris"

    with pytest.raises(SystemExit):
        wg.remove_lutris_game(launch, [launch], removal_options())


def test_remove_lutris_game_dry_run_changes_nothing(fake_home, monkeypatch, capsys):
    launch, install, prefix, settings_path, shortcuts, cache = make_lutris_removal_game(
        fake_home
    )
    monkeypatch.setattr(wg, "lutris_running", lambda: False)

    code = wg.remove_lutris_game(
        launch, [launch], removal_options(dry_run=True, yes=True)
    )

    assert code == 0
    assert "would uninstall lutris" in capsys.readouterr().err
    assert install.is_dir()
    assert prefix.is_dir()
    assert settings_path.is_file()
    assert all(path.is_file() for path in shortcuts)
    assert json.loads(cache.read_text(encoding="utf-8")) == {
        "1": str(install),
        "2": "/keep/me",
    }
    with sqlite3.connect(wg.LUTRIS_DATA / "pga.db") as connection:
        assert connection.execute(
            "select installed, runner from games where id=1"
        ).fetchone() == (1, "wine")


def test_remove_lutris_game_removes_files_and_hides_the_game(
    fake_home, monkeypatch, capsys
):
    launch, install, prefix, settings_path, shortcuts, cache = make_lutris_removal_game(
        fake_home
    )
    monkeypatch.setattr(wg, "lutris_running", lambda: False)

    code = wg.remove_lutris_game(launch, [launch], removal_options())

    assert code == 0
    assert "uninstall lutris" in capsys.readouterr().err
    assert not install.exists()
    assert not prefix.exists()
    assert not settings_path.exists()
    assert all(not path.exists() for path in shortcuts)
    assert json.loads(cache.read_text(encoding="utf-8")) == {"2": "/keep/me"}
    with sqlite3.connect(wg.LUTRIS_DATA / "pga.db") as connection:
        assert connection.execute(
            "select installed, runner from games where id=1"
        ).fetchone() == (0, "")
        assert connection.execute(
            "select installed, runner from games where id=2"
        ).fetchone() == (1, "wine")
        category_id = connection.execute(
            "select id from categories where name='.hidden'"
        ).fetchone()[0]
        assert connection.execute(
            "select 1 from games_categories where game_id=1 and category_id=?",
            (category_id,),
        ).fetchone() == (1,)


def test_remove_lutris_game_keeps_the_prefix(fake_home, monkeypatch):
    launch, install, prefix, settings_path, shortcuts, cache = make_lutris_removal_game(
        fake_home
    )
    monkeypatch.setattr(wg, "lutris_running", lambda: False)

    assert (
        wg.remove_lutris_game(launch, [launch], removal_options(keep_prefix=True)) == 0
    )

    assert not install.exists()
    assert prefix.is_dir()
    assert not settings_path.exists()
    assert all(not path.exists() for path in shortcuts)
    assert json.loads(cache.read_text(encoding="utf-8")) == {"2": "/keep/me"}


def test_remove_lutris_game_keeps_the_settings(fake_home, monkeypatch):
    launch, install, prefix, settings_path, shortcuts, cache = make_lutris_removal_game(
        fake_home
    )
    monkeypatch.setattr(wg, "lutris_running", lambda: False)

    assert (
        wg.remove_lutris_game(launch, [launch], removal_options(keep_settings=True))
        == 0
    )

    assert not install.exists()
    assert not prefix.exists()
    assert settings_path.is_file()
    assert all(not path.exists() for path in shortcuts)
    assert json.loads(cache.read_text(encoding="utf-8")) == {"2": "/keep/me"}


def test_remove_lutris_game_keeps_a_shared_install_and_prefix(fake_home, monkeypatch):
    launch, install, prefix, _, _, _ = make_lutris_removal_game(fake_home)
    other = make_prefix_launch(prefix, install, source="lutris")
    monkeypatch.setattr(wg, "lutris_running", lambda: False)

    assert wg.remove_lutris_game(launch, [launch, other], removal_options()) == 0

    assert install.is_dir()
    assert prefix.is_dir()


def test_remove_lutris_game_without_optional_files(fake_home, monkeypatch):
    launch, _, _, settings_path, shortcuts, cache = make_lutris_removal_game(fake_home)
    settings_path.unlink()
    for path in shortcuts:
        path.unlink()
    cache.unlink()
    monkeypatch.setattr(wg, "lutris_running", lambda: False)

    assert wg.remove_lutris_game(launch, [launch], removal_options()) == 0

    with sqlite3.connect(wg.LUTRIS_DATA / "pga.db") as connection:
        assert connection.execute(
            "select installed, runner from games where id=1"
        ).fetchone() == (0, "")


def test_remove_lutris_game_reports_a_failed_shortcut_removal(
    fake_home, monkeypatch, capsys
):
    launch, _, _, _, shortcuts, _ = make_lutris_removal_game(fake_home)
    shortcuts[0].unlink()
    shortcuts[0].mkdir()
    monkeypatch.setattr(wg, "lutris_running", lambda: False)

    code = wg.remove_lutris_game(launch, [launch], removal_options())

    assert code == 1
    assert "could not remove" in capsys.readouterr().err
    with sqlite3.connect(wg.LUTRIS_DATA / "pga.db") as connection:
        assert connection.execute(
            "select installed, runner from games where id=1"
        ).fetchone() == (0, "")


def test_remove_lutris_game_warns_when_lutris_is_running(
    fake_home, monkeypatch, capsys
):
    launch, _, _, _, _, _ = make_lutris_removal_game(fake_home)
    monkeypatch.setattr(wg, "lutris_running", lambda: True)

    assert wg.remove_lutris_game(launch, [launch], removal_options()) == 0

    assert "Lutris is running" in capsys.readouterr().err


def test_cleanup_games_removes_missing_heroic_entry_without_hiding(
    fake_home, monkeypatch, capsys
):
    launch, install, prefix, settings_paths = make_heroic_removal_game(fake_home)
    shutil.rmtree(install)
    monkeypatch.setattr(wg, "heroic_running", lambda: False)

    assert wg.cleanup_games([launch], removal_options()) == 0

    assert 'clean up heroic/epic "Demo"' in capsys.readouterr().err
    installed = json.loads(
        wg.HEROIC_STORE_INSTALLED["epic"].read_text(encoding="utf-8")
    )
    assert installed == {"keep": {"title": "Keep"}}
    hidden = json.loads(wg.HEROIC_HIDDEN_CONFIG.read_text(encoding="utf-8"))
    assert hidden["games"]["hidden"] == [{"appName": "keep", "title": "Keep"}]
    assert prefix.is_dir()
    assert all(path.exists() for path in settings_paths)


def test_cleanup_games_dry_run_changes_nothing(fake_home, monkeypatch, capsys):
    launch, install, prefix, settings_paths = make_heroic_removal_game(fake_home)
    shutil.rmtree(install)
    monkeypatch.setattr(wg, "heroic_running", lambda: False)

    code = wg.cleanup_games([launch], removal_options(dry_run=True, yes=True))

    assert code == 0
    assert "would clean up heroic/epic" in capsys.readouterr().err
    installed = json.loads(
        wg.HEROIC_STORE_INSTALLED["epic"].read_text(encoding="utf-8")
    )
    assert set(installed) == {"app1", "keep"}
    assert prefix.is_dir()
    assert all(path.exists() for path in settings_paths)


def test_cleanup_games_refuses_without_confirmation(fake_home, monkeypatch):
    launch, install, _, _ = make_heroic_removal_game(fake_home)
    shutil.rmtree(install)
    monkeypatch.setattr(wg, "heroic_running", lambda: False)
    monkeypatch.setattr(wg.sys.stdin, "isatty", lambda: False)

    assert wg.cleanup_games([launch], removal_options(yes=False)) == 1

    installed = json.loads(
        wg.HEROIC_STORE_INSTALLED["epic"].read_text(encoding="utf-8")
    )
    assert set(installed) == {"app1", "keep"}


def test_cleanup_games_skips_games_present_on_disk(fake_home, capsys):
    launch, _, _, _ = make_heroic_removal_game(fake_home)

    assert wg.cleanup_games([launch], removal_options()) == 0

    assert "no missing entries" in capsys.readouterr().err
    installed = json.loads(
        wg.HEROIC_STORE_INSTALLED["epic"].read_text(encoding="utf-8")
    )
    assert set(installed) == {"app1", "keep"}


def test_cleanup_games_keeps_directories_whose_executable_is_missing(
    fake_home, tmp_path, capsys
):
    launch, _, _, _ = make_heroic_removal_game(fake_home)
    launch.game_exe = str(Path(launch.install_dir) / "Missing.exe")

    assert wg.cleanup_games([launch], removal_options()) == 0

    assert "no missing entries" in capsys.readouterr().err


def test_cleanup_games_lutris_marks_uninstalled_without_hiding(
    fake_home, monkeypatch, capsys
):
    launch, install, prefix, settings_path, shortcuts, cache = make_lutris_removal_game(
        fake_home
    )
    shutil.rmtree(install)
    monkeypatch.setattr(wg, "lutris_running", lambda: False)

    assert wg.cleanup_games([launch], removal_options()) == 0

    assert 'clean up lutris "Lutris Game"' in capsys.readouterr().err
    assert prefix.is_dir()
    assert settings_path.is_file()
    assert all(path.is_file() for path in shortcuts)
    assert json.loads(cache.read_text(encoding="utf-8")) == {
        "1": str(install),
        "2": "/keep/me",
    }
    with sqlite3.connect(wg.LUTRIS_DATA / "pga.db") as connection:
        assert connection.execute(
            "select installed, runner from games where id=1"
        ).fetchone() == (0, "")
        assert connection.execute(
            "select installed, runner from games where id=2"
        ).fetchone() == (1, "wine")
        assert (
            connection.execute(
                "select name from sqlite_master where type='table' and name='categories'"
            ).fetchone()
            is None
        )


# --------------------------------------------------------------------------
# Shortcuts, caches, and confirmation
# --------------------------------------------------------------------------


def test_xdg_desktop_dir_from_the_environment(fake_home, monkeypatch):
    target = fake_home.home / "Custom Desktop"
    monkeypatch.setenv("XDG_DESKTOP_DIR", str(target))

    assert wg.xdg_desktop_dir() == target


def test_xdg_desktop_dir_from_user_dirs(fake_home, monkeypatch):
    monkeypatch.delenv("XDG_DESKTOP_DIR")
    write_file(
        fake_home.home / ".config" / "user-dirs.dirs",
        b'XDG_DESKTOP_DIR="$HOME/MyDesktop"\n',
    )

    assert wg.xdg_desktop_dir() == fake_home.home / "MyDesktop"


def test_xdg_desktop_dir_falls_back_to_desktop(fake_home, monkeypatch):
    monkeypatch.delenv("XDG_DESKTOP_DIR")

    assert wg.xdg_desktop_dir() == fake_home.home / "Desktop"


def test_lutris_shortcut_paths(fake_home):
    launch = simple_launch(fake_home.home, lutris_id=7, lutris_slug="demo")
    data_home = Path(os.environ["XDG_DATA_HOME"])
    desktop = Path(os.environ["XDG_DESKTOP_DIR"])

    paths = wg.lutris_shortcut_paths(launch)

    names = [
        "net.lutris.demo-7.desktop",
        "demo-7.desktop",
        "demo.desktop",
    ]
    assert paths == [data_home / "applications" / name for name in names] + [
        desktop / name for name in names
    ]


def test_lutris_shortcut_paths_without_an_id_or_slug(fake_home):
    assert wg.lutris_shortcut_paths(simple_launch(fake_home.home)) == []
    assert (
        wg.lutris_shortcut_paths(
            simple_launch(fake_home.home, lutris_id=7, lutris_slug="")
        )
        == []
    )


def test_lutris_path_cache_path(fake_home, monkeypatch):
    assert wg.lutris_path_cache_path() == (
        fake_home.home / ".cache" / "lutris" / "game-paths.json"
    )

    monkeypatch.setenv("XDG_CACHE_HOME", str(fake_home.home / "cache"))
    assert wg.lutris_path_cache_path() == (
        fake_home.home / "cache" / "lutris" / "game-paths.json"
    )


def test_lutris_path_cache_has(fake_home):
    cache = wg.lutris_path_cache_path()

    assert not wg.lutris_path_cache_has(1)

    write_file(cache, b"not json")
    assert not wg.lutris_path_cache_has(1)

    write_json(cache, {"1": "/games/demo"})
    assert wg.lutris_path_cache_has(1)
    assert not wg.lutris_path_cache_has(2)


def test_remove_lutris_path_cache(fake_home):
    cache = wg.lutris_path_cache_path()

    assert wg.remove_lutris_path_cache(1) is None

    write_file(cache, b"not json")
    assert wg.remove_lutris_path_cache(1) is None

    write_json(cache, {"1": "/games/demo", "2": "/games/keep"})
    assert wg.remove_lutris_path_cache(1) is None
    assert json.loads(cache.read_text(encoding="utf-8")) == {"2": "/games/keep"}
    assert wg.remove_lutris_path_cache(1) is None


def test_remove_lutris_path_cache_reports_a_write_failure(fake_home, monkeypatch):
    cache = wg.lutris_path_cache_path()
    write_json(cache, {"1": "/games/demo"})

    def fail(path, data):
        raise OSError("read-only")

    monkeypatch.setattr(wg, "save_json", fail)

    assert wg.remove_lutris_path_cache(1) == f"{cache}: read-only"


def test_print_paths_and_removal_summary(capsys, tmp_path):
    wg.print_paths("Remove", [])
    assert capsys.readouterr().err == ""

    entries = [("directory", tmp_path / "game"), ("prefix", tmp_path / "prefix")]
    wg.print_paths("Remove", entries)
    err = capsys.readouterr().err
    assert err.startswith("Remove:\n")
    assert str(tmp_path / "game") in err
    assert str(tmp_path / "prefix") in err

    wg.print_removal_summary(
        "uninstall demo", entries, [("installed", tmp_path / "installed.json")], []
    )
    err = capsys.readouterr().err
    assert "wine.game: uninstall demo" in err
    assert "Update:" in err
    assert "installed.json" in err


class FakeStdin(io.StringIO):
    """A stdin replacement that looks like a terminal."""

    def isatty(self) -> bool:
        return True


@pytest.mark.parametrize(
    "answer,expected",
    [
        ("y\n", True),
        ("YES\n", True),
        ("n\n", False),
        ("\n", False),
    ],
)
def test_confirm_removal_with_a_terminal(answer, expected, monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", FakeStdin(answer))

    assert wg.confirm_removal(SimpleNamespace(yes=False)) is expected

    err = capsys.readouterr().err
    assert "Proceed? [y/N]" in err
    assert ("cancelled" in err) is (not expected)


def test_confirm_removal_with_yes(monkeypatch, capsys):
    monkeypatch.setattr(wg.sys.stdin, "isatty", lambda: True)

    assert wg.confirm_removal(SimpleNamespace(yes=True)) is True
    assert capsys.readouterr().err == ""


def test_confirm_removal_refuses_without_a_terminal(monkeypatch, capsys):
    monkeypatch.setattr(wg.sys.stdin, "isatty", lambda: False)

    assert wg.confirm_removal(SimpleNamespace(yes=False)) is False
    assert "use --yes" in capsys.readouterr().err


class FakeProcEntry:
    """A fake /proc/<pid> entry."""

    def __init__(
        self,
        name: str,
        *,
        comm: str = "",
        cmdline: bytes = b"",
        fail_comm: bool = False,
        fail_cmdline: bool = False,
    ):
        self.name = name
        self.comm = comm
        self.cmdline = cmdline
        self.fail_comm = fail_comm
        self.fail_cmdline = fail_cmdline

    def __truediv__(self, part: str):
        return FakeProcPart(self, part)


class FakeProcPart:
    """One file below a fake /proc entry."""

    def __init__(self, entry: FakeProcEntry, name: str):
        self.entry = entry
        self.name = name

    def read_text(self, encoding: str = "utf-8") -> str:
        if self.name == "comm":
            if self.entry.fail_comm:
                raise OSError("no comm")
            return self.entry.comm
        raise OSError("unknown file")

    def read_bytes(self) -> bytes:
        if self.name == "cmdline":
            if self.entry.fail_cmdline:
                raise OSError("no cmdline")
            return self.entry.cmdline
        raise OSError("unknown file")


def launcher_running_with(monkeypatch, entries) -> bool:
    monkeypatch.setattr(wg.Path, "iterdir", lambda self: iter(entries))
    return wg.launcher_running({"heroic", "heroic-games-launcher"})


def test_launcher_running_from_comm(monkeypatch):
    assert launcher_running_with(monkeypatch, [FakeProcEntry("42", comm="Heroic\n")])


def test_launcher_running_from_cmdline(monkeypatch):
    assert launcher_running_with(
        monkeypatch,
        [
            FakeProcEntry("1", comm="init"),
            FakeProcEntry(
                "42",
                comm="node",
                cmdline=b"/usr/bin/heroic-games-launcher\0--flag\0",
            ),
        ],
    )


def test_launcher_running_ignores_unrelated_processes(monkeypatch):
    assert not launcher_running_with(
        monkeypatch,
        [
            FakeProcEntry("self", comm="heroic"),
            FakeProcEntry("42", comm="firefox", cmdline=b"/usr/bin/firefox\0"),
        ],
    )


def test_launcher_running_skips_unreadable_process_files(monkeypatch):
    assert not launcher_running_with(
        monkeypatch,
        [
            FakeProcEntry("42", comm="", fail_comm=True, fail_cmdline=True),
            FakeProcEntry("43", comm="heroic", fail_comm=True),
        ],
    )


def test_launcher_running_without_proc(monkeypatch):
    def fail(self):
        raise OSError("no proc")

    monkeypatch.setattr(wg.Path, "iterdir", fail)

    assert not wg.launcher_running({"heroic"})


def test_heroic_running_and_lutris_running_names(monkeypatch):
    seen = []

    def fake_launcher_running(names):
        seen.append(names)
        return True

    monkeypatch.setattr(wg, "launcher_running", fake_launcher_running)

    assert wg.heroic_running()
    assert wg.lutris_running()
    assert seen == [
        {"heroic", "heroic-games-launcher"},
        {"lutris"},
    ]


# --------------------------------------------------------------------------
# Selection and execution helpers
# --------------------------------------------------------------------------


def test_default_launch_uses_wineprefix_from_the_environment(tmp_path, monkeypatch):
    exe = tmp_path / "Game.exe"
    monkeypatch.setenv("WINEPREFIX", str(tmp_path / "prefix"))
    monkeypatch.setattr(wg, "system_wine", lambda: "/usr/bin/wine")

    launch = wg.default_launch(str(exe))

    assert launch.source == "default"
    assert launch.kind == "wine"
    assert launch.runner == "/usr/bin/wine"
    assert launch.prefix == str(tmp_path / "prefix")
    assert launch.env == {"WINEPREFIX": str(tmp_path / "prefix")}
    assert launch.notes == ["using WINEPREFIX from the environment"]
    assert launch.workdir == str(tmp_path)
    assert launch.title == "Game"
    assert launch.install_dir == str(tmp_path)


def test_default_launch_infers_a_prefix_from_drive_c(tmp_path, monkeypatch):
    monkeypatch.delenv("WINEPREFIX", raising=False)
    exe = tmp_path / "prefix" / "drive_c" / "Game.exe"
    monkeypatch.setattr(wg, "system_wine", lambda: "wine")

    launch = wg.default_launch(str(exe))

    assert launch.prefix == str(tmp_path / "prefix")
    assert launch.notes == ["prefix inferred from /drive_c/ path"]


def test_default_launch_without_a_prefix(tmp_path, monkeypatch):
    monkeypatch.delenv("WINEPREFIX", raising=False)
    monkeypatch.setattr(wg, "system_wine", lambda: None)

    launch = wg.default_launch(str(tmp_path / "Game.exe"))

    assert launch.prefix is None
    assert launch.env == {}
    assert launch.notes == []
    assert launch.runner == "wine"


def test_find_launch_prefers_an_exact_executable_match(tmp_path):
    exact = simple_launch(tmp_path, "Exact", title="Exact")
    loose = simple_launch(
        tmp_path,
        "Loose",
        title="Loose",
        install_dir=str(tmp_path),
        game_exe=None,
    )

    assert wg.find_launch([loose, exact], exact.game_exe) is exact
    assert wg.find_launch([loose, exact], exact.game_exe).score == (
        3,
        len(os.path.realpath(exact.install_dir)),
    )


def test_find_launch_prefers_the_most_specific_install_dir(tmp_path):
    parent = simple_launch(
        tmp_path,
        "Parent",
        title="Parent",
        install_dir=str(tmp_path),
        game_exe=None,
    )
    child = simple_launch(tmp_path, "Child", title="Child")
    exe = write_file(Path(child.install_dir) / "nested" / "Game.exe")

    assert wg.find_launch([parent, child], str(exe)) is child


def test_find_launch_prefers_heroic_on_a_tie(tmp_path):
    heroic = simple_launch(tmp_path, "Heroic", title="Heroic")
    lutris = simple_launch(
        tmp_path,
        "Lutris",
        title="Lutris",
        source="lutris",
        store="lutris",
        install_dir=heroic.install_dir,
    )

    assert wg.find_launch([lutris, heroic], heroic.game_exe) is heroic


def test_find_launch_falls_back_to_the_default(tmp_path, monkeypatch):
    monkeypatch.delenv("WINEPREFIX", raising=False)
    monkeypatch.setattr(wg, "system_wine", lambda: "/usr/bin/wine")

    launch = wg.find_launch([], str(tmp_path / "Game.exe"))

    assert launch.source == "default"
    assert launch.score == (0, 0)


def test_resolve_executable_finds_existing_files(tmp_path, monkeypatch):
    exe = write_file(tmp_path / "Game.exe")
    monkeypatch.chdir(tmp_path)

    assert wg.resolve_executable(str(exe), []) == str(exe.resolve())
    assert wg.resolve_executable("Game.exe", []) == str(exe.resolve())


def test_resolve_executable_by_bare_name(tmp_path):
    launch = simple_launch(tmp_path, "Game")

    assert wg.resolve_executable("game.exe", [launch]) == launch.game_exe


def test_resolve_executable_by_unique_substring(tmp_path):
    launch = simple_launch(tmp_path, "Sleeper", title="Citizen Sleeper")

    assert wg.resolve_executable("sleeper", [launch]) == launch.game_exe


def test_resolve_executable_reports_an_ambiguous_name(tmp_path):
    first = simple_launch(tmp_path / "one", "Game")
    second = simple_launch(tmp_path / "two", "Game")

    with pytest.raises(SystemExit):
        wg.resolve_executable("Game.exe", [first, second])

    with pytest.raises(SystemExit):
        wg.resolve_executable("game", [first, second])


def test_resolve_executable_reports_a_missing_game(tmp_path):
    with pytest.raises(SystemExit):
        wg.resolve_executable("missing", [simple_launch(tmp_path)])


def test_list_games_reports_no_matches(capsys):
    assert wg.list_games([]) == 0
    assert "no matching games" in capsys.readouterr().err


def test_list_games_prints_and_filters(tmp_path, capsys):
    first = simple_launch(tmp_path, "Hades", title="Hades")
    second = simple_launch(
        tmp_path,
        "Sleeper",
        title="Citizen Sleeper",
        store="heroic/gog",
    )

    assert wg.list_games([second, first]) == 0
    out = capsys.readouterr().out
    assert "TYPE" in out and "GAME" in out and "RUNNER" in out
    assert out.index("Hades") < out.index("Citizen Sleeper")

    assert wg.list_games([first, second], "sleeper") == 0
    out = capsys.readouterr().out
    assert "Citizen Sleeper" in out
    assert "Hades" not in out

    assert wg.list_games([first, second], "missing") == 0
    assert "no matching games" in capsys.readouterr().err


def test_list_games_shows_install_directories_without_an_executable(tmp_path, capsys):
    launch = simple_launch(tmp_path, "Game", game_exe=None)

    assert wg.list_games([launch]) == 0
    assert str(Path(launch.install_dir)).rstrip("/") + "/" in capsys.readouterr().out


def test_list_games_shows_size_column(tmp_path, capsys):
    launch = simple_launch(tmp_path, "Game")
    write_file(Path(launch.install_dir) / "data.bin", b"x" * 2048)

    assert wg.list_games([launch]) == 0
    out = capsys.readouterr().out
    assert "SIZE" in out
    assert "2.0 KiB" in out


def test_list_games_sorts_by_every_column(tmp_path, capsys):
    first = simple_launch(
        tmp_path / "one",
        "Alpha",
        title="Zeta",
        store="heroic/gog",
        runner_label="Wine",
    )
    second = simple_launch(
        tmp_path / "two",
        "Beta",
        title="Alpha",
        store="heroic/epic",
        runner_label="Proton",
    )
    write_file(Path(first.install_dir) / "data.bin", b"x" * 4096)
    write_file(Path(second.install_dir) / "data.bin", b"x" * 1024)

    cases = [
        ("type", [second, first], "heroic/epic", "heroic/gog"),
        ("game", [second, first], "Alpha", "Zeta"),
        ("runner", [second, first], "Proton", "Wine"),
        ("size", [second, first], "Alpha", "Zeta"),
        ("-size", [first, second], "Zeta", "Alpha"),
        ("executable", [second, first], "Alpha.exe", "Beta.exe"),
    ]
    for sort, launches, before, after in cases:
        assert wg.list_games(launches, sort=sort) == 0
        out = capsys.readouterr().out
        assert out.index(before) < out.index(after), sort


def test_list_games_rejects_an_unknown_sort_column(tmp_path, capsys):
    launch = simple_launch(tmp_path, "Game")

    with pytest.raises(SystemExit):
        wg.list_games([launch], sort="missing")

    assert "unknown sort column" in capsys.readouterr().err


def test_print_detection(tmp_path, capsys):
    launch = simple_launch(
        tmp_path,
        "Game",
        notes=["a note"],
        prefix=str(tmp_path / "prefix"),
    )

    wg.print_detection(launch, launch.game_exe, stream=sys.stderr)
    err = capsys.readouterr().err
    assert 'heroic "Game"' in err
    assert "executable:" in err
    assert "prefix:" in err
    assert "note:       a note" in err

    wg.print_detection(launch, launch.game_exe, stream=sys.stderr, program="alt.exe")
    err = capsys.readouterr().err
    assert "program:    alt.exe" in err
    assert "game:" in err
    assert "executable:" not in err


def test_print_detection_without_a_prefix(tmp_path, capsys):
    launch = simple_launch(tmp_path, "Game", prefix=None)

    wg.print_detection(launch, launch.game_exe, stream=sys.stderr)

    assert "prefix:" not in capsys.readouterr().err


def test_launch_command_variants(tmp_path, monkeypatch):
    launch = make_launch(tmp_path)
    launch.kind = "proton"
    monkeypatch.setattr(wg, "GAMEMODERUN", "/usr/bin/gamemoderun")

    assert launch.command("game.exe", ["-x"], gamemode=True) == [
        "/usr/bin/gamemoderun",
        "/bin/true",
        "waitforexitandrun",
        "game.exe",
        "-x",
    ]

    launch.wrappers = [["gamemoderun"]]
    assert launch.command("game.exe", [], gamemode=True) == [
        "gamemoderun",
        "/bin/true",
        "waitforexitandrun",
        "game.exe",
    ]

    launch.wrappers = [["mangohud"], ["gamescope", "-f"]]
    assert launch.command("game.exe", [], gamemode=False) == [
        "mangohud",
        "gamescope",
        "-f",
        "/bin/true",
        "waitforexitandrun",
        "game.exe",
    ]

    launch.kind = "native"
    assert launch.command("game.exe", [], gamemode=False) == [
        "mangohud",
        "gamescope",
        "-f",
        "game.exe",
    ]


def test_launch_full_env(tmp_path, monkeypatch):
    launch = make_launch(tmp_path)
    monkeypatch.setenv("WINEPREFIX", "old")
    monkeypatch.setenv("EXTRA", "keep")

    env = launch.full_env()

    assert env["WINEPREFIX"] == launch.prefix
    assert env["EXTRA"] == "keep"


@pytest.mark.parametrize(
    "exe,expected",
    [
        ("/games/Setup.msi", ("msiexec", ["/i", "/games/Setup.msi"])),
        ("/games/Launch.lnk", ("start", ["/unix", "/games/Launch.lnk"])),
        ("/games/Game.exe", ("/games/Game.exe", [])),
    ],
)
def test_real_wine_executable(tmp_path, exe, expected):
    program, args, _workdir = wg.real_wine_executable(exe, str(tmp_path))

    assert (program, args) == expected


def test_collect_launches(monkeypatch):
    heroic = object()
    lutris = object()
    monkeypatch.setattr(wg, "heroic_candidates", lambda: [heroic])
    monkeypatch.setattr(wg, "lutris_candidates", lambda: [lutris])

    assert wg.collect_launches() == [heroic, lutris]


def test_use_umu_ignores_non_wine_launches(tmp_path):
    launch = make_launch(tmp_path)
    launch.kind = "proton"
    launch.proton_dir = "/proton"

    wg.use_umu(launch)

    assert launch.kind == "proton"
    assert launch.notes == []


def test_use_umu_without_umu_run(tmp_path, monkeypatch):
    launch = make_launch(tmp_path)
    launch.proton_dir = "/proton"
    monkeypatch.setattr(wg, "UMU_RUN", None)

    wg.use_umu(launch)

    assert launch.kind == "wine"
    assert launch.notes == [
        "umu-run not found; using Proton's wine binary (no protonfixes)"
    ]


def test_use_umu_rejects_a_32_bit_prefix(tmp_path, monkeypatch):
    launch = make_launch(tmp_path)
    launch.proton_dir = "/proton"
    launch.env["WINEARCH"] = "win32"
    monkeypatch.setattr(wg, "UMU_RUN", "/usr/bin/umu-run")

    with pytest.raises(SystemExit):
        wg.use_umu(launch)


def test_use_umu_configures_the_launch(tmp_path, monkeypatch):
    launch = make_launch(tmp_path)
    launch.proton_dir = "/proton"
    launch.env["UMU_ID"] = "umu-1"
    monkeypatch.setattr(wg, "UMU_RUN", "/usr/bin/umu-run")

    wg.use_umu(launch)

    assert launch.kind == "umu"
    assert launch.runner == "/usr/bin/umu-run"
    assert launch.runner_label == "Wine via umu"
    assert launch.env["PROTONPATH"] == "/proton"
    assert launch.env["GAMEID"] == "umu-1"
    assert launch.env["WINEPREFIX"] == launch.prefix
    assert launch.notes == [
        f"umu uses {os.path.join(launch.prefix, 'pfx')} as the Wine prefix"
    ]


def test_use_umu_keeps_an_existing_protonpath_and_uses_the_lutris_id(
    tmp_path, monkeypatch
):
    launch = make_launch(tmp_path)
    launch.proton_dir = "/proton"
    launch.env["PROTONPATH"] = "/custom/proton"
    launch.store_service = "gog"
    launch.service_id = "123"
    monkeypatch.setattr(wg, "UMU_RUN", "/usr/bin/umu-run")
    monkeypatch.setattr(wg, "lutris_umu_id", lambda service, appid: "gog-123")

    wg.use_umu(launch)

    assert launch.env["PROTONPATH"] == "/custom/proton"
    assert launch.env["GAMEID"] == "gog-123"


def test_use_umu_runs_the_latest_ge_proton(tmp_path, monkeypatch):
    launch = make_launch(tmp_path)
    launch.ge_proton = True
    monkeypatch.setattr(wg, "UMU_RUN", "/usr/bin/umu-run")

    wg.use_umu(launch)

    assert launch.kind == "umu"
    assert launch.runner == "/usr/bin/umu-run"
    assert launch.runner_label == "Wine via umu"
    assert launch.env["PROTONPATH"] == "GE-Proton"
    assert launch.env["GAMEID"] == "umu-default"


def test_use_umu_without_umu_run_falls_back_to_system_wine_for_ge_proton(
    tmp_path, monkeypatch
):
    launch = make_launch(tmp_path)
    launch.ge_proton = True
    monkeypatch.setattr(wg, "UMU_RUN", None)
    monkeypatch.setattr(wg, "system_wine", lambda: "/usr/bin/wine")

    wg.use_umu(launch)

    assert launch.kind == "wine"
    assert launch.runner == "/usr/bin/wine"
    assert launch.runner_label == "system Wine"
    assert launch.proton_dir is None
    assert launch.notes == ["umu-run not found; using system Wine"]


# --------------------------------------------------------------------------
# Lutris candidates
# --------------------------------------------------------------------------


def test_lutris_rows_without_a_database(fake_home):
    assert wg.lutris_rows() == []


def test_lutris_rows_with_an_unreadable_database(fake_home):
    write_file(fake_home.lutris_data / "pga.db", b"not sqlite")

    assert wg.lutris_rows() == []


def test_lutris_config_path(fake_home):
    base = fake_home.lutris_config / "games" / "demo"
    write_file(base)

    assert wg.lutris_config_path("demo") == base
    assert wg.lutris_config_path(None) is None

    base.unlink()
    write_file(base.with_suffix(".yml"))
    assert wg.lutris_config_path("demo") == base.with_suffix(".yml")

    base.with_suffix(".yml").unlink()
    write_file(Path(f"{base}.yml"))
    assert wg.lutris_config_path("demo") == Path(f"{base}.yml")

    Path(f"{base}.yml").unlink()
    assert wg.lutris_config_path("demo") is None


def test_lutris_candidates_wine_game(fake_home):
    install = fake_home.home / "Games" / "Lutris Game"
    exe = write_file(install / "Game.exe")
    prefix = install / "prefix"
    prefix.mkdir()
    version = "wine-ge-9-1"
    runner = write_file(
        fake_home.lutris_data / "runners" / "wine" / version / "bin" / "wine"
    )
    config = {
        "game": {
            "exe": str(exe),
            "prefix": str(prefix),
            "args": "-windowed --name '$GAMEDIR'",
            "arch": "win64",
            "env": {"GAME": "$GAMEDIR/value"},
        },
        "system": {
            "env": {"SYSTEM": "1"},
            "prefix_command": "gamescope -f",
        },
        "wine": {
            "version": version,
            "overrides": {"d3d11": "n, b"},
            "esync": True,
            "fsync": False,
            "dxvk": True,
        },
    }
    write_file(
        fake_home.lutris_config / "games" / "demo.yml",
        json.dumps(config).encode(),
    )
    write_lutris_database([])
    with sqlite3.connect(fake_home.lutris_data / "pga.db") as connection:
        connection.execute(
            "insert into games(id, name, installed, runner) values (7, ?, 1, 'wine')",
            ("Lutris Game",),
        )
        connection.commit()
    database = fake_home.lutris_data / "pga.db"
    with sqlite3.connect(database) as connection:
        connection.execute("alter table games add column slug text")
        connection.execute("alter table games add column directory text")
        connection.execute("alter table games add column configpath text")
        connection.execute("alter table games add column executable text")
        connection.execute("alter table games add column service text")
        connection.execute("alter table games add column service_id text")
        connection.execute(
            "update games set slug='lutris-game', directory=?, configpath='demo',"
            " executable='Game.exe', service='gog', service_id='9' where id=7",
            (str(install),),
        )
        connection.commit()

    launch = wg.lutris_candidates()[0]

    assert launch.source == "lutris"
    assert launch.store == "lutris"
    assert launch.title == "Lutris Game"
    assert launch.label == f'Lutris "Lutris Game" [{version}]'
    assert launch.kind == "wine"
    assert launch.runner == str(runner)
    assert launch.runner_label == version
    assert launch.prefix == str(prefix)
    assert launch.workdir == str(install)
    assert launch.game_exe == str(exe)
    assert launch.install_dir == str(install)
    assert launch.proton_dir is None
    assert launch.env["WINEPREFIX"] == str(prefix)
    assert launch.env["WINEARCH"] == "win64"
    assert launch.env["WINEDLLOVERRIDES"] == "d3d11=n,b"
    assert launch.env["WINEESYNC"] == "1"
    assert launch.env["WINEFSYNC"] == "0"
    assert launch.env["WINE_USE_DXVK"] == "1"
    assert launch.env["GAME"] == str(install / "value")
    assert launch.env["SYSTEM"] == "1"
    assert launch.wrappers == [["gamescope", "-f"]]
    assert launch.args == ["-windowed", "--name", str(install)]
    assert launch.lutris_id == 7
    assert launch.lutris_slug == "lutris-game"
    assert launch.lutris_configpath == "demo"
    assert launch.store_service == "gog"
    assert launch.service_id == "9"


def test_lutris_candidates_native_game(fake_home):
    install = fake_home.home / "Games" / "Native"
    exe = write_file(install / "Game")
    write_lutris_database([])
    database = fake_home.lutris_data / "pga.db"
    with sqlite3.connect(database) as connection:
        connection.execute("alter table games add column slug text")
        connection.execute("alter table games add column directory text")
        connection.execute("alter table games add column configpath text")
        connection.execute("alter table games add column executable text")
        connection.execute("alter table games add column service text")
        connection.execute("alter table games add column service_id text")
        connection.execute(
            "insert into games(id, name, installed, runner, directory, executable)"
            " values (1, 'Native', 1, 'linux', ?, ?)",
            (str(install), str(exe)),
        )
        connection.execute("update games set configpath='native' where id=1")
        connection.commit()
    write_file(fake_home.lutris_config / "games" / "native.yml", b"game:\n  exe: ''\n")

    launch = wg.lutris_candidates()[0]

    assert launch.kind == "native"
    assert launch.runner == str(exe)
    assert launch.runner_label == "native"
    assert launch.prefix is None
    assert launch.proton_dir is None


def test_lutris_candidates_falls_back_to_system_wine(fake_home, monkeypatch):
    install = fake_home.home / "Games" / "Game"
    write_file(install / "Game.exe")
    write_lutris_database([])
    database = fake_home.lutris_data / "pga.db"
    with sqlite3.connect(database) as connection:
        connection.execute("alter table games add column slug text")
        connection.execute("alter table games add column directory text")
        connection.execute("alter table games add column configpath text")
        connection.execute("alter table games add column executable text")
        connection.execute("alter table games add column service text")
        connection.execute("alter table games add column service_id text")
        connection.execute(
            "insert into games(id, name, installed, runner, directory, executable)"
            " values (1, 'Game', 1, 'wine', ?, 'Game.exe')",
            (str(install),),
        )
        connection.commit()
    write_file(
        fake_home.lutris_config / "games" / "demo.yml",
        b"wine:\n  version: missing-version\n",
    )
    with sqlite3.connect(database) as connection:
        connection.execute("update games set configpath='demo' where id=1")
        connection.commit()
    monkeypatch.setattr(wg, "system_wine", lambda: "/usr/bin/wine")

    launch = wg.lutris_candidates()[0]

    assert launch.runner == "/usr/bin/wine"
    assert launch.runner_label == "system Wine"
    assert launch.notes == [
        "Lutris Wine runner missing-version not found; using system Wine"
    ]
    assert launch.proton_dir is None


def test_lutris_candidates_proton_runner(fake_home):
    install = fake_home.home / "Games" / "Game"
    write_file(install / "Game.exe")
    version = "wine-ge-9-1"
    runner_root = fake_home.lutris_data / "runners" / "wine" / version
    write_file(runner_root / "bin" / "wine")
    write_file(runner_root / "proton")
    write_lutris_database([])
    database = fake_home.lutris_data / "pga.db"
    with sqlite3.connect(database) as connection:
        connection.execute("alter table games add column slug text")
        connection.execute("alter table games add column directory text")
        connection.execute("alter table games add column configpath text")
        connection.execute("alter table games add column executable text")
        connection.execute("alter table games add column service text")
        connection.execute("alter table games add column service_id text")
        connection.execute(
            "insert into games(id, name, installed, runner, directory, executable)"
            " values (1, 'Game', 1, 'wine', ?, 'Game.exe')",
            (str(install),),
        )
        connection.commit()
    write_file(
        fake_home.lutris_config / "games" / "demo.yml",
        f"wine:\n  version: {version}\n".encode(),
    )
    with sqlite3.connect(database) as connection:
        connection.execute("update games set configpath='demo' where id=1")
        connection.commit()

    launch = wg.lutris_candidates()[0]

    assert launch.proton_dir == str(runner_root)
    assert launch.kind == "wine"


def test_lutris_candidates_default_to_the_latest_ge_proton(fake_home, monkeypatch):
    install = fake_home.home / "Games" / "Game"
    exe = write_file(install / "Game.exe")
    prefix = install / "prefix"
    prefix.mkdir()
    write_lutris_database([])
    database = fake_home.lutris_data / "pga.db"
    with sqlite3.connect(database) as connection:
        connection.execute("alter table games add column slug text")
        connection.execute("alter table games add column directory text")
        connection.execute("alter table games add column configpath text")
        connection.execute("alter table games add column executable text")
        connection.execute("alter table games add column service text")
        connection.execute("alter table games add column service_id text")
        connection.execute(
            "insert into games(id, name, installed, runner, directory, executable)"
            " values (1, 'Game', 1, 'wine', ?, 'Game.exe')",
            (str(install),),
        )
        connection.commit()
    write_file(
        fake_home.lutris_config / "games" / "demo.yml",
        yaml.safe_dump({"game": {"exe": str(exe), "prefix": str(prefix)}}).encode(),
    )
    with sqlite3.connect(database) as connection:
        connection.execute("update games set configpath='demo' where id=1")
        connection.commit()
    monkeypatch.setattr(wg, "UMU_RUN", "/usr/bin/umu-run")

    launch = wg.lutris_candidates()[0]

    assert launch.kind == "wine"
    assert launch.runner == "/usr/bin/umu-run"
    assert launch.runner_label == "ge-proton"
    assert launch.proton_dir is None
    assert launch.ge_proton is True
    assert launch.env["WINEPREFIX"] == str(prefix)


# --------------------------------------------------------------------------
# CLI behaviour
# --------------------------------------------------------------------------


def test_main_list_without_games(monkeypatch, capsys):
    monkeypatch.setattr(wg, "collect_launches", list)

    assert wg.main(["list"]) == 0
    assert "no matching games" in capsys.readouterr().err


def test_main_list_with_fixture_games(tmp_path, monkeypatch, capsys):
    first = simple_launch(tmp_path, "Hades", title="Hades")
    second = simple_launch(
        tmp_path,
        "Sleeper",
        title="Citizen Sleeper",
        store="heroic/gog",
    )
    monkeypatch.setattr(wg, "collect_launches", lambda: [second, first])

    assert wg.main(["list"]) == 0
    out = capsys.readouterr().out
    assert "Hades" in out
    assert "Citizen Sleeper" in out

    assert wg.main(["list", "sleeper"]) == 0
    out = capsys.readouterr().out
    assert "Citizen Sleeper" in out
    assert "Hades" not in out


def test_main_without_arguments_lists_games(tmp_path, monkeypatch, capsys):
    first = simple_launch(tmp_path, "Hades", title="Hades")
    second = simple_launch(
        tmp_path,
        "Sleeper",
        title="Citizen Sleeper",
        store="heroic/gog",
    )
    monkeypatch.setattr(wg, "collect_launches", lambda: [second, first])

    assert wg.main([]) == 0
    out = capsys.readouterr().out
    assert "Hades" in out
    assert "Citizen Sleeper" in out


def test_main_sorts_the_default_listing(tmp_path, monkeypatch, capsys):
    small = simple_launch(tmp_path / "small", "Small", title="Small")
    large = simple_launch(tmp_path / "large", "Large", title="Large")
    write_file(Path(large.install_dir) / "data.bin", b"x" * 4096)
    monkeypatch.setattr(wg, "collect_launches", lambda: [small, large])

    for args in (["list", "--sort=-size"], ["list", "-u=-size"]):
        assert wg.main(args) == 0
        out = capsys.readouterr().out
        assert out.index("Large") < out.index("Small")


def test_main_requires_a_selector_for_run_and_rm(monkeypatch, capsys):
    monkeypatch.setattr(wg, "collect_launches", list)

    with pytest.raises(SystemExit) as error:
        wg.main(["rm"])
    assert error.value.code == 2

    with pytest.raises(SystemExit) as error:
        wg.main(["run", "update.exe"])
    assert error.value.code == 2
    assert "run needs a game executable" in capsys.readouterr().err


def test_main_reports_an_ambiguous_selector(tmp_path, monkeypatch, capsys):
    first = simple_launch(tmp_path / "one", "Game")
    second = simple_launch(tmp_path / "two", "Game")
    monkeypatch.setattr(wg, "collect_launches", lambda: [first, second])
    monkeypatch.chdir(tmp_path)

    with pytest.raises(SystemExit) as error:
        wg.main(["Game.exe"])

    assert error.value.code == 1
    assert "ambiguous" in capsys.readouterr().err


@pytest.mark.parametrize(
    "args",
    [
        ["--keep-prefix", "game.exe"],
        ["--keep-settings", "game.exe"],
        ["--yes", "game.exe"],
        ["--list"],
        ["--rm", "game.exe"],
        ["--run", "update.exe", "game.exe"],
        ["--dry-run", "--list"],
        ["rm", "--list"],
        ["rm", "--run", "update.exe", "game.exe"],
        ["rm", "--prefix", "/prefix", "game.exe"],
        ["rm", "--wine", "/wine", "game.exe"],
        ["rm", "--proton", "/proton", "game.exe"],
        ["rm", "--no-umu", "game.exe"],
        ["list", "--run", "update.exe"],
        ["--sort=size", "game.exe"],
    ],
)
def test_main_rejects_invalid_combinations(args, monkeypatch):
    monkeypatch.setattr(wg, "collect_launches", list)

    with pytest.raises(SystemExit) as error:
        wg.main(args)

    assert error.value.code == 2


def test_main_rm_dry_run_prints_paths_and_changes_nothing(
    fake_home, monkeypatch, capsys
):
    launch, install, prefix, settings_paths = make_heroic_removal_game(fake_home)
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])
    monkeypatch.setattr(wg, "heroic_running", lambda: False)

    assert wg.main(["rm", "--dry-run", launch.game_exe]) == 0

    err = capsys.readouterr().err
    assert "would uninstall heroic/epic" in err
    assert "dry run; nothing removed" in err
    assert install.is_dir()
    assert prefix.is_dir()
    assert all(path.exists() for path in settings_paths)


def test_main_rm_yes_removes_a_fake_game(fake_home, monkeypatch):
    launch, install, prefix, settings_paths = make_heroic_removal_game(fake_home)
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])
    monkeypatch.setattr(wg, "heroic_running", lambda: False)

    assert wg.main(["rm", "--yes", launch.game_exe]) == 0

    assert not install.exists()
    assert not prefix.exists()
    assert all(not path.exists() for path in settings_paths)


def test_main_rm_keep_prefix_and_settings(fake_home, monkeypatch):
    launch, install, prefix, settings_paths = make_heroic_removal_game(fake_home)
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])
    monkeypatch.setattr(wg, "heroic_running", lambda: False)

    assert (
        wg.main(
            [
                "rm",
                "--yes",
                "--keep-prefix",
                "--keep-settings",
                launch.game_exe,
            ]
        )
        == 0
    )

    assert not install.exists()
    assert prefix.is_dir()
    assert all(path.exists() for path in settings_paths)


def test_main_rm_lutris_game(fake_home, monkeypatch):
    launch, install, prefix, settings_path, shortcuts, cache = make_lutris_removal_game(
        fake_home
    )
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])
    monkeypatch.setattr(wg, "lutris_running", lambda: False)

    assert wg.main(["rm", "--yes", launch.game_exe]) == 0

    assert not install.exists()
    assert not prefix.exists()
    assert not settings_path.exists()
    assert all(not path.exists() for path in shortcuts)
    assert json.loads(cache.read_text(encoding="utf-8")) == {"2": "/keep/me"}


def test_main_cleanup_yes_removes_missing_entries(fake_home, monkeypatch):
    launch, install, prefix, settings_paths = make_heroic_removal_game(fake_home)
    shutil.rmtree(install)
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])
    monkeypatch.setattr(wg, "heroic_running", lambda: False)

    assert wg.main(["cleanup", "--yes"]) == 0

    installed = json.loads(
        wg.HEROIC_STORE_INSTALLED["epic"].read_text(encoding="utf-8")
    )
    assert installed == {"keep": {"title": "Keep"}}
    hidden = json.loads(wg.HEROIC_HIDDEN_CONFIG.read_text(encoding="utf-8"))
    assert hidden["games"]["hidden"] == [{"appName": "keep", "title": "Keep"}]
    assert prefix.is_dir()
    assert all(path.exists() for path in settings_paths)


def test_main_rm_rejects_launcherless_games(tmp_path, monkeypatch):
    launch = simple_launch(tmp_path, "Game", source="default", store="system")
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])

    with pytest.raises(SystemExit):
        wg.main(["rm", launch.game_exe])


def test_main_dry_run_prints_environment_and_command(tmp_path, monkeypatch, capsys):
    launch = make_launch(tmp_path)
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])
    monkeypatch.setattr(wg, "GAMEMODERUN", None)

    assert wg.main(["--dry-run", launch.game_exe, "-windowed"]) == 0

    out = capsys.readouterr().out
    assert f"env WINEPREFIX={launch.prefix}" in out
    assert f"cd {launch.workdir}" in out
    assert "/bin/true" in out
    assert "-windowed" in out


def test_main_quiet_dry_run_hides_detection(tmp_path, monkeypatch, capsys):
    launch = make_launch(tmp_path)
    printed = []
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])
    monkeypatch.setattr(wg, "GAMEMODERUN", None)
    monkeypatch.setattr(
        wg, "print_detection", lambda *args, **kwargs: printed.append(args)
    )

    assert wg.main(["--dry-run", "--quiet", launch.game_exe]) == 0

    assert printed == []
    assert "wine.game: dry run" in capsys.readouterr().err


def test_main_reports_a_missing_gamemoderun(tmp_path, monkeypatch, capsys):
    launch = make_launch(tmp_path)
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])
    monkeypatch.setattr(wg, "GAMEMODERUN", None)

    assert wg.main(["--dry-run", launch.game_exe]) == 0

    assert "gamemoderun not found" in capsys.readouterr().err


def test_main_uses_the_gamemode_keepalive_helper(tmp_path, monkeypatch, capsys):
    launch = make_launch(tmp_path)
    helper = write_file(tmp_path / "gamemode-hold", b"#!/bin/sh\n")
    helper.chmod(0o755)
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])
    monkeypatch.setattr(wg, "GAMEMODERUN", "/usr/bin/gamemoderun")
    monkeypatch.setattr(wg, "GAMEMODE_HOLD", helper)
    monkeypatch.delenv("GAMEMODERUNEXEC", raising=False)

    assert wg.main(["--dry-run", "--quiet", launch.game_exe]) == 0

    out = capsys.readouterr().out
    assert f"env GAMEMODERUNEXEC={helper}" in out
    assert "/usr/bin/gamemoderun" in out


def test_main_respects_an_existing_gamemode_wrapper(tmp_path, monkeypatch, capsys):
    launch = make_launch(tmp_path)
    helper = write_file(tmp_path / "gamemode-hold", b"#!/bin/sh\n")
    helper.chmod(0o755)
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])
    monkeypatch.setattr(wg, "GAMEMODERUN", "/usr/bin/gamemoderun")
    monkeypatch.setattr(wg, "GAMEMODE_HOLD", helper)
    monkeypatch.setenv("GAMEMODERUNEXEC", "/custom/gamemode-wrapper")

    assert wg.main(["--dry-run", "--quiet", launch.game_exe]) == 0

    out = capsys.readouterr().out
    assert str(helper) not in out
    assert "env GAMEMODERUNEXEC=" not in out


def test_main_reports_a_missing_runner(tmp_path, monkeypatch):
    launch = make_launch(tmp_path)
    launch.runner = "missing-wine"
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])
    monkeypatch.setattr(wg, "GAMEMODERUN", None)
    monkeypatch.setattr(wg.shutil, "which", lambda name: None)

    with pytest.raises(SystemExit):
        wg.main(["--dry-run", launch.game_exe])


def test_main_overrides_the_prefix(tmp_path, monkeypatch, capsys):
    launch = make_launch(tmp_path)
    override = tmp_path / "override"
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])
    monkeypatch.setattr(wg, "GAMEMODERUN", None)

    assert (
        wg.main(["--dry-run", "--quiet", "--prefix", str(override), launch.game_exe])
        == 0
    )

    out = capsys.readouterr().out
    assert f"env WINEPREFIX={override}" in out


def test_main_overrides_the_wine_binary(tmp_path, monkeypatch, capsys):
    launch = make_launch(tmp_path)
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])
    monkeypatch.setattr(wg, "GAMEMODERUN", None)

    assert (
        wg.main(["--dry-run", "--quiet", "--wine", "/bin/echo", launch.game_exe]) == 0
    )

    assert "/bin/echo" in capsys.readouterr().out


def test_main_proton_requires_a_prefix(tmp_path, monkeypatch):
    launch = make_launch(tmp_path)
    launch.prefix = None
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])
    monkeypatch.setattr(wg, "GAMEMODERUN", None)

    with pytest.raises(SystemExit):
        wg.main(["--dry-run", "--proton", "/proton", launch.game_exe])


def test_main_rejects_run_for_native_games(tmp_path, monkeypatch):
    launch = simple_launch(tmp_path, "Native", kind="native")
    program = write_file(tmp_path / "update.exe")
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])
    monkeypatch.setattr(wg, "GAMEMODERUN", None)

    with pytest.raises(SystemExit):
        wg.main(["run", "--dry-run", str(program), launch.game_exe])


def test_main_rejects_run_without_a_prefix(tmp_path, monkeypatch):
    launch = make_launch(tmp_path)
    launch.prefix = None
    program = write_file(tmp_path / "update.exe")
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])
    monkeypatch.setattr(wg, "GAMEMODERUN", None)

    with pytest.raises(SystemExit):
        wg.main(["run", "--dry-run", str(program), launch.game_exe])


def test_main_uses_proton_wine_with_no_umu(tmp_path, monkeypatch):
    launch = make_launch(tmp_path)
    launch.proton_dir = str(tmp_path / "proton")
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])
    monkeypatch.setattr(wg, "GAMEMODERUN", None)
    monkeypatch.setattr(wg, "UMU_RUN", "/bin/true")

    assert wg.main(["--dry-run", "--no-umu", launch.game_exe]) == 0

    assert launch.notes == ["using Proton's wine binary directly (--no-umu)"]


def test_main_uses_umu_for_a_lutris_proton_game(tmp_path, monkeypatch, capsys):
    launch = make_launch(tmp_path)
    launch.source = "lutris"
    launch.store = "lutris"
    launch.proton_dir = str(tmp_path / "proton")
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])
    monkeypatch.setattr(wg, "GAMEMODERUN", None)
    monkeypatch.setattr(wg, "UMU_RUN", "/bin/true")

    assert wg.main(["--dry-run", "--quiet", launch.game_exe]) == 0

    out = capsys.readouterr().out
    assert "/bin/true waitforexitandrun" in out
    assert "GAMEID=umu-default" in out


def test_main_uses_the_latest_ge_proton_for_a_default_lutris_game(
    tmp_path, monkeypatch, capsys
):
    launch = make_launch(tmp_path)
    launch.source = "lutris"
    launch.store = "lutris"
    launch.ge_proton = True
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])
    monkeypatch.setattr(wg, "GAMEMODERUN", None)
    monkeypatch.setattr(wg, "UMU_RUN", "/bin/true")

    assert wg.main(["--dry-run", "--quiet", launch.game_exe]) == 0

    out = capsys.readouterr().out
    assert "/bin/true waitforexitandrun" in out
    assert "PROTONPATH=GE-Proton" in out
    assert "GAMEID=umu-default" in out


def test_main_runs_a_shortcut_through_start_unix(tmp_path, monkeypatch, capsys):
    launch = make_launch(tmp_path)
    shortcut = write_file(Path(launch.install_dir) / "Launch Game.lnk")
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])
    monkeypatch.setattr(wg, "GAMEMODERUN", None)

    assert wg.main(["--dry-run", "--quiet", str(shortcut)]) == 0

    out = capsys.readouterr().out
    assert "/bin/true start /unix" in out
    assert str(shortcut) in out


def test_main_runs_a_ge_proton_shortcut_through_start_unix(
    tmp_path, monkeypatch, capsys
):
    launch = make_launch(tmp_path)
    launch.source = "lutris"
    launch.store = "lutris"
    launch.ge_proton = True
    shortcut = write_file(Path(launch.install_dir) / "Launch Game.lnk")
    monkeypatch.setattr(wg, "collect_launches", lambda: [launch])
    monkeypatch.setattr(wg, "GAMEMODERUN", None)
    monkeypatch.setattr(wg, "UMU_RUN", "/bin/true")

    assert wg.main(["--dry-run", "--quiet", str(shortcut)]) == 0

    out = capsys.readouterr().out
    assert "/bin/true waitforexitandrun start /unix" in out
    assert str(shortcut) in out


# ---------------------------------------------------------------------------
# wine.game add
# ---------------------------------------------------------------------------

wga = wg


LUTRIS_SCHEMA = """
CREATE TABLE games (
    id INTEGER PRIMARY KEY,
    name TEXT,
    slug TEXT,
    installer_slug TEXT,
    parent_slug TEXT,
    platform TEXT,
    runner TEXT,
    executable TEXT,
    directory TEXT,
    updated DATETIME,
    lastplayed INTEGER,
    installed INTEGER,
    installed_at INTEGER,
    year INTEGER,
    configpath TEXT,
    has_custom_banner INTEGER,
    has_custom_icon INTEGER,
    playtime REAL,
    hidden INTEGER,
    service TEXT,
    service_id TEXT,
    sortname TEXT,
    has_custom_coverart_big INTEGER,
    discord_id TEXT
);
CREATE TABLE categories (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT);
CREATE TABLE games_categories (game_id INTEGER, category_id INTEGER);
"""


@pytest.fixture
def isolated_home(tmp_path, monkeypatch):
    """Point every launcher path at a throwaway home directory."""
    home = tmp_path / "home"
    heroic = home / ".config" / "heroic"
    lutris_config = home / ".config" / "lutris"
    lutris_data = home / ".local" / "share" / "lutris"
    (heroic / "store").mkdir(parents=True)
    (heroic / "GamesConfig").mkdir()
    (lutris_config / "games").mkdir(parents=True)
    lutris_data.mkdir(parents=True)

    monkeypatch.setattr(wga, "HOME", home)
    monkeypatch.setattr(wga, "HEROIC_DIR", heroic)
    monkeypatch.setattr(wga, "LUTRIS_CONFIG", lutris_config)
    monkeypatch.setattr(wga, "LUTRIS_DATA", lutris_data)
    monkeypatch.setattr(wga, "LUTRIS_DATABASE", lutris_data / "pga.db")
    monkeypatch.setattr(wga, "HEROIC_LIBRARY", heroic / "sideload_apps" / "library.json")
    monkeypatch.setattr(wga, "HEROIC_GAMES_CONFIG", heroic / "GamesConfig")
    monkeypatch.setattr(wga, "HEROIC_STORE_CONFIG", heroic / "store" / "config.json")
    monkeypatch.setattr(wga, "HEROIC_HIDDEN_CONFIG", heroic / "store" / "config.json")
    monkeypatch.setenv("WINEPREFIX", "")
    return home


def write_executable(path: Path, size: int = 1024) -> Path:
    """Create a fake executable of the requested size."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


def make_prefix(root: Path, pfx_layout: bool = False) -> Path:
    """Create a prefix with drive_c and return the Wine prefix."""
    prefix = root / "pfx" if pfx_layout else root
    (prefix / "drive_c").mkdir(parents=True)
    return prefix


def options(**overrides) -> SimpleNamespace:
    """Build the option namespace used by the add functions."""
    values = {
        "force": False,
        "dry_run": False,
        "verbose": False,
        "move": False,
        "yes": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.mark.parametrize(
    "value,expected",
    [
        ("setup_cyberpunk_2077_2.3_(64bit)_(83622).exe", "Cyberpunk 2077"),
        ("BusSimulator21-Win64-Shipping.exe", "Bus Simulator 21"),
        ("TheWitcher3", "The Witcher 3"),
        ("Monument Valley.exe", "Monument Valley"),
        ("Cyberpunk2077", "Cyberpunk 2077"),
        ("[GOG] Cyberpunk 2077", "Cyberpunk 2077"),
        ("CitizenSleeperXbYLR", "Citizen Sleeper"),
        ("TheDarksideDetectivehsD4J", "The Darkside Detective"),
        ("KatanaZERO", "Katana ZERO"),
        ("FIFA23", "FIFA 23"),
        ("HalfLife2", "Half Life 2"),
    ],
)
def test_clean_title(value, expected):
    assert wga.clean_title(value) == expected


@pytest.mark.parametrize(
    "value,expected",
    [
        ("CitizenSleeperXbYLR", "CitizenSleeper"),
        ("TheDarksideDetectivehsD4J", "TheDarksideDetective"),
        ("ThiefvWwV2", "Thief"),
        ("MortalShell", "MortalShell"),
        ("AerialKnightsNeverYield", "AerialKnightsNeverYield"),
        ("DokiDokiLitClubPlus", "DokiDokiLitClubPlus"),
        ("Cyberpunk2077", "Cyberpunk2077"),
        ("PAYDAY2", "PAYDAY2"),
    ],
)
def test_strip_random_suffix(value, expected):
    assert wga.strip_random_suffix(value) == expected


def test_infer_title_prefers_descriptive_exe_stem(tmp_path):
    exe = write_executable(tmp_path / "CitizenSleeperXbYLR" / "Citizen Sleeper.exe")
    assert wga.infer_title(exe) == "Citizen Sleeper"


def test_infer_title_uses_folder_for_helper_exe(tmp_path):
    exe = write_executable(tmp_path / "TheWitcher3" / "redprelauncher.exe")
    assert wga.infer_title(exe) == "The Witcher 3"


def test_infer_title_uses_gog_metadata(tmp_path):
    game_dir = tmp_path / "SomeGame"
    game_dir.mkdir()
    (game_dir / "goggame-1.info").write_text(
        json.dumps(
            {
                "gameId": "1",
                "rootGameId": "1",
                "name": "The Real Title",
                "playTasks": [
                    {"type": "FileTask", "path": "Game.exe", "isPrimary": True}
                ],
            }
        ),
        encoding="utf-8",
    )
    exe = write_executable(game_dir / "Game.exe")
    assert wga.infer_title(exe) == "The Real Title"


def test_detect_prefix(tmp_path):
    prefix = make_prefix(tmp_path / "Prefix")
    exe = write_executable(prefix / "drive_c" / "GOG Games" / "Game" / "Game.exe")
    assert wga.detect_prefix(exe) == prefix


def test_detect_prefix_keeps_pfx_layout(tmp_path):
    prefix = make_prefix(tmp_path / "Prefix", pfx_layout=True)
    exe = write_executable(prefix / "drive_c" / "GOG Games" / "Game" / "Game.exe")
    assert wga.detect_prefix(exe) == prefix


def test_infer_install_root_climbs_generic_directories(tmp_path):
    prefix = make_prefix(tmp_path / "Prefix")
    exe = write_executable(prefix / "drive_c" / "GOG Games" / "Title" / "bin" / "Game.exe")
    assert wga.infer_install_root(exe, prefix) == prefix / "drive_c" / "GOG Games" / "Title"


def test_find_installed_exe_skips_helpers(tmp_path):
    prefix = make_prefix(tmp_path / "Prefix", pfx_layout=True)
    game = prefix / "drive_c" / "GOG Games" / "Test Game"
    write_executable(game / "Game.exe", 2_000_000)
    main = write_executable(game / "bin" / "TestGame-Win64-Shipping.exe", 8_000_000)
    write_executable(game / "UnityCrashHandler64.exe", 9_000_000)
    write_executable(game / "unins000.exe", 9_000_000)
    write_executable(game / "_CommonRedist" / "vcredist_x64.exe", 9_000_000)
    write_executable(prefix / "drive_c" / "Program Files" / "Other" / "Other.exe", 20_000_000)

    found, shortlist = wga.find_installed_exe(prefix, "Test Game", set())

    assert found == main
    assert shortlist


def test_find_installed_exe_prefers_new_files(tmp_path):
    prefix = make_prefix(tmp_path / "Prefix")
    game = prefix / "drive_c" / "GOG Games" / "Test Game"
    old = write_executable(game / "OldGame.exe", 20_000_000)
    new = write_executable(game / "NewGame.exe", 1_000_000)

    found, _ = wga.find_installed_exe(prefix, "Test Game", {old})

    assert found == new


def test_add_heroic_writes_library_and_config(isolated_home):
    prefix = make_prefix(isolated_home / "Prefixes" / "Test Game", pfx_layout=True)
    exe = write_executable(prefix / "drive_c" / "GOG Games" / "Test Game" / "Game.exe")
    directory = exe.parent
    runner = wga.Runner(
        kind="proton",
        binary="/bin/true",
        name="Proton Test",
        wine_version={"bin": "/bin/true", "name": "Proton Test", "type": "proton"},
    )
    game = wga.Game(
        target=exe,
        title="Test Game",
        exe=exe,
        directory=directory,
        install_dir=directory,
        prefix=prefix,
        args=["-windowed"],
        gog=None,
    )

    assert wga.add_heroic(game, runner, options(), prefix) == 0

    library = json.loads(wga.HEROIC_LIBRARY.read_text(encoding="utf-8"))
    record = library["games"][0]
    assert record["title"] == "Test Game"
    assert record["install"]["executable"] == str(exe)
    assert record["folder_name"] == str(directory)
    assert record["is_installed"] is True

    config_path = wga.HEROIC_GAMES_CONFIG / f"{record['app_name']}.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    app_config = config[record["app_name"]]
    assert app_config["winePrefix"] == str(prefix.parent)
    assert app_config["wineVersion"]["type"] == "proton"
    assert app_config["launcherArgs"] == "-windowed"


def test_add_heroic_requires_force_to_update(isolated_home):
    prefix = make_prefix(isolated_home / "Prefixes" / "Game")
    exe = write_executable(prefix / "drive_c" / "GOG Games" / "Game" / "Game.exe")
    runner = wga.Runner(kind="wine", binary="/bin/true", name="Wine")
    game = wga.Game(
        target=exe,
        title="Game",
        exe=exe,
        directory=exe.parent,
        install_dir=exe.parent,
        prefix=prefix,
        args=[],
        gog=None,
    )

    assert wga.add_heroic(game, runner, options(), prefix) == 0
    with pytest.raises(SystemExit):
        wga.add_heroic(game, runner, options(), prefix)

    assert wga.add_heroic(game, runner, options(force=True), prefix) == 0
    library = json.loads(wga.HEROIC_LIBRARY.read_text(encoding="utf-8"))
    assert len(library["games"]) == 1


def test_add_lutris_writes_yaml_and_database(isolated_home):
    with sqlite3.connect(wga.LUTRIS_DATABASE) as connection:
        connection.executescript(LUTRIS_SCHEMA)

    prefix = make_prefix(isolated_home / "Games" / "Test Game")
    exe = write_executable(prefix / "drive_c" / "GOG Games" / "Test Game" / "Game.exe")
    directory = prefix / "drive_c" / "GOG Games" / "Test Game"
    runner = wga.Runner(kind="wine", binary="/bin/true", name="Wine Test", version="wine-test")
    game = wga.Game(
        target=exe,
        title="Test Game",
        exe=exe,
        directory=prefix,
        install_dir=directory,
        prefix=prefix,
        args=["-windowed"],
        gog=None,
    )

    assert wga.add_lutris(game, runner, options(), prefix) == 0

    rows = wga.lutris_rows()
    assert len(rows) == 1
    row = rows[0]
    assert row["name"] == "Test Game"
    assert row["runner"] == "wine"
    assert row["directory"] == str(prefix)

    config_path = wga.lutris_config_file(row["configpath"])
    assert config_path is not None and config_path.is_file()
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    assert config["game"]["exe"] == str(exe)
    assert config["game"]["prefix"] == str(prefix)
    assert config["game"]["args"] == "-windowed"
    assert config["wine"]["version"] == "wine-test"


def test_move_install_dir_moves_game(isolated_home):
    prefix = make_prefix(isolated_home / "Prefixes" / "Demo Game")
    source = isolated_home / "Downloads" / "Demo Game"
    exe = write_executable(source / "bin" / "Demo Game.exe")
    runner = wga.Runner(kind="wine", binary="/bin/true", name="Wine")

    destination = wga.move_install_dir(
        source, prefix, runner, "Demo Game", options(move=True, yes=True)
    )

    expected = prefix / "drive_c" / "Games" / "Demo Game"
    assert destination == expected
    assert not source.exists()
    assert (expected / "bin" / exe.name).is_file()


def test_move_install_dir_dry_run_keeps_source(isolated_home):
    prefix = make_prefix(isolated_home / "Prefixes" / "Demo Game")
    source = isolated_home / "Downloads" / "Demo Game"
    write_executable(source / "Demo Game.exe")
    runner = wga.Runner(kind="wine", binary="/bin/true", name="Wine")

    destination = wga.move_install_dir(
        source, prefix, runner, "Demo Game", options(move=True, dry_run=True)
    )

    assert destination == prefix / "drive_c" / "Games" / "Demo Game"
    assert source.is_dir()
    assert not destination.exists()


@pytest.mark.parametrize("source_name", ["", "Downloads", "Games"])
def test_move_refuses_container_directories(isolated_home, source_name):
    prefix = make_prefix(isolated_home / "Prefixes" / "Demo Game")
    source = isolated_home / source_name if source_name else isolated_home
    source.mkdir(parents=True, exist_ok=True)

    assert wga.protected_move_source(source, prefix) is not None


def test_move_refuses_source_containing_prefix(isolated_home):
    prefix = make_prefix(isolated_home / "Prefixes" / "Demo Game")
    parent = prefix.parent

    assert wga.protected_move_source(parent, prefix) is not None


def test_main_move_into_prefix(isolated_home):
    wga.HEROIC_STORE_CONFIG.write_text(
        json.dumps(
            {
                "settings": {
                    "wineVersion": {"bin": "/bin/true", "name": "Test Wine", "type": "wine"}
                }
            }
        ),
        encoding="utf-8",
    )
    source = isolated_home / "Downloads" / "Demo Game"
    exe = write_executable(source / "Demo Game.exe")
    prefix = isolated_home / "Prefixes" / "Demo Game"

    assert (
        wga.main(
            [
                "add",
                "--move",
                "--yes",
                "--launcher",
                "heroic",
                "--prefix",
                str(prefix),
                str(exe),
            ]
        )
        == 0
    )

    moved_exe = prefix / "drive_c" / "Games" / "Demo Game" / "Demo Game.exe"
    assert moved_exe.is_file()
    assert not source.exists()
    library = json.loads(wga.HEROIC_LIBRARY.read_text(encoding="utf-8"))
    assert library["games"][0]["install"]["executable"] == str(moved_exe)


def test_main_move_updates_existing_entry(isolated_home):
    wga.HEROIC_STORE_CONFIG.write_text(
        json.dumps(
            {
                "settings": {
                    "wineVersion": {"bin": "/bin/true", "name": "Test Wine", "type": "wine"}
                }
            }
        ),
        encoding="utf-8",
    )
    source = isolated_home / "Downloads" / "Demo Game"
    exe = write_executable(source / "Demo Game.exe")
    prefix = isolated_home / "Prefixes" / "Demo Game"
    base = ["--launcher", "heroic", "--prefix", str(prefix), str(exe)]

    assert wga.main(["add", *base]) == 0
    first = json.loads(wga.HEROIC_LIBRARY.read_text(encoding="utf-8"))
    app_name = first["games"][0]["app_name"]

    assert wga.main(["add", "--move", "--yes", "--force", *base]) == 0

    library = json.loads(wga.HEROIC_LIBRARY.read_text(encoding="utf-8"))
    assert len(library["games"]) == 1
    assert library["games"][0]["app_name"] == app_name
    assert library["games"][0]["install"]["executable"].startswith(str(prefix))
    assert not source.exists()


def test_add_lutris_updates_previous_exe(isolated_home):
    with sqlite3.connect(wga.LUTRIS_DATABASE) as connection:
        connection.executescript(LUTRIS_SCHEMA)

    prefix = make_prefix(isolated_home / "Games" / "Demo Game")
    source = isolated_home / "Downloads" / "Demo Game"
    old_exe = write_executable(source / "Demo Game.exe")
    runner = wga.Runner(kind="wine", binary="/bin/true", name="Wine")

    first = wga.Game(
        target=old_exe,
        title="Demo Game",
        exe=old_exe,
        directory=source,
        install_dir=source,
        prefix=prefix,
        args=[],
        gog=None,
    )
    assert wga.add_lutris(first, runner, options(), prefix) == 0

    destination = wga.move_install_dir(
        source, prefix, runner, "Demo Game", options(move=True, yes=True)
    )
    assert destination is not None
    new_exe = destination / old_exe.name
    second = wga.Game(
        target=new_exe,
        title="Demo Game",
        exe=new_exe,
        directory=destination,
        install_dir=destination,
        prefix=prefix,
        args=[],
        gog=None,
    )

    assert (
        wga.add_lutris(second, runner, options(force=True), prefix, previous_exe=old_exe)
        == 0
    )
    rows = wga.lutris_rows()
    assert len(rows) == 1
    config = yaml.safe_load(wga.lutris_config_file(rows[0]["configpath"]).read_text())
    assert config["game"]["exe"] == str(new_exe)


def test_adjust_runner_uses_wine_for_plain_prefix(isolated_home, monkeypatch):
    prefix = make_prefix(isolated_home / "Prefix")
    wga.HEROIC_STORE_CONFIG.write_text(
        json.dumps(
            {
                "settings": {
                    "wineVersion": {"bin": "/bin/true", "name": "Proton", "type": "proton"}
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(wga, "system_wine", lambda: "/bin/true")
    runner = wga.Runner(kind="proton", binary="/bin/true", name="Proton")
    adjusted = wga.adjust_runner_for_prefix(
        runner,
        prefix,
        "heroic",
        SimpleNamespace(install=False, wine=None, proton=None, runner=None),
    )
    assert adjusted.kind == "wine"


def test_adjust_runner_keeps_proton_for_pfx_prefix(isolated_home):
    prefix = make_prefix(isolated_home / "Prefix", pfx_layout=True)
    wga.HEROIC_STORE_CONFIG.write_text(
        json.dumps(
            {
                "settings": {
                    "wineVersion": {"bin": "/bin/true", "name": "Proton", "type": "proton"}
                }
            }
        ),
        encoding="utf-8",
    )
    runner = wga.Runner(kind="wine", binary="/bin/true", name="Wine")
    adjusted = wga.adjust_runner_for_prefix(
        runner,
        prefix,
        "heroic",
        SimpleNamespace(install=False, wine=None, proton=None, runner=None),
    )
    assert adjusted.kind == "proton"


def test_main_dry_run_does_not_write(isolated_home, monkeypatch):
    prefix = make_prefix(isolated_home / "Prefixes" / "Game")
    exe = write_executable(prefix / "drive_c" / "GOG Games" / "Game" / "Game.exe")
    wga.HEROIC_STORE_CONFIG.write_text(
        json.dumps(
            {
                "settings": {
                    "wineVersion": {"bin": "/bin/true", "name": "Test Wine", "type": "wine"}
                }
            }
        ),
        encoding="utf-8",
    )

    assert wga.main(["add", "--dry-run", "--launcher", "heroic", str(exe)]) == 0
    assert not wga.HEROIC_LIBRARY.exists()

    assert wga.main(["add", "--launcher", "heroic", str(exe)]) == 0
    assert wga.HEROIC_LIBRARY.is_file()
