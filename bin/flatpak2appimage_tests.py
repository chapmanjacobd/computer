#!/usr/bin/env pytest
# 0BSD (BSD Zero Clause)

"""Tests for flatpak2appimage."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import shlex
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).with_name("flatpak2appimage")
_LOADER = importlib.machinery.SourceFileLoader("flatpak2appimage", str(_SCRIPT))
_SPEC = importlib.util.spec_from_loader("flatpak2appimage", _LOADER)
assert _SPEC is not None
f2a = importlib.util.module_from_spec(_SPEC)
sys.modules["flatpak2appimage"] = f2a
_LOADER.exec_module(f2a)


SRB2_METADATA = """\
[Application]
name=org.srb2.SRB2
runtime=org.freedesktop.Platform/x86_64/26.08
sdk=org.freedesktop.Sdk/x86_64/26.08
command=release.sh

[Context]
shared=ipc;network;
sockets=fallback-x11;pulseaudio;wayland;
devices=all;
persistent=.srb2;

[Environment]
SRB2WADDIR=/app/share/games/srb2

[Extension org.srb2.SRB2.Debug]
directory=lib/debug
autodelete=true
no-autodownload=true
"""


def write_executable(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)
    return path


def test_parse_metadata_reads_srb2_example() -> None:
    meta = f2a.parse_metadata(SRB2_METADATA)

    assert meta.app_id == "org.srb2.SRB2"
    assert meta.runtime == "org.freedesktop.Platform/x86_64/26.08"
    assert meta.command == "release.sh"
    assert meta.shared == ("ipc", "network")
    assert meta.sockets == ("fallback-x11", "pulseaudio", "wayland")
    assert meta.devices == ("all",)
    assert meta.persistent == (".srb2",)
    assert meta.filesystems == ()
    assert meta.environment == {"SRB2WADDIR": "/app/share/games/srb2"}


def test_parse_metadata_defaults_missing_context_lists() -> None:
    meta = f2a.parse_metadata(
        "[Application]\n"
        "name=org.example.Bare\n"
        "runtime=org.freedesktop.Platform/x86_64/24.08\n"
        "command=bare\n"
    )

    assert meta.shared == ()
    assert meta.sockets == ()
    assert meta.devices == ()
    assert meta.persistent == ()
    assert meta.filesystems == ()
    assert meta.environment == {}
    assert meta.session_bus == {}
    assert meta.system_bus == {}


def test_parse_metadata_reads_bus_policy_and_filesystems() -> None:
    meta = f2a.parse_metadata(
        "[Application]\n"
        "name=org.example.App\n"
        "runtime=runtime/x86_64/1\n"
        "command=app\n"
        "\n"
        "[Context]\n"
        "filesystems=home;xdg-download:ro;/mnt/data;\n"
        "\n"
        "[Session Bus Policy]\n"
        "org.freedesktop.portal.*=talk\n"
        "org.example.Service=own\n"
        "\n"
        "[System Bus Policy]\n"
        "org.freedesktop.UDisks2=talk\n"
    )

    assert meta.filesystems == ("home", "xdg-download:ro", "/mnt/data")
    assert meta.session_bus == {
        "org.freedesktop.portal.*": "talk",
        "org.example.Service": "own",
    }
    assert meta.system_bus == {"org.freedesktop.UDisks2": "talk"}


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (".srb2", ".srb2"),
        (".config/MyApp", ".config/MyApp"),
    ],
)
def test_validate_persistent_path_accepts_relative_paths(
    value: str, expected: str
) -> None:
    assert f2a.validate_persistent_path(value) == expected


@pytest.mark.parametrize(
    "value",
    ["", "/absolute", "..", "a/../b", "../escape", "a/.."],
)
def test_validate_persistent_path_rejects_escape_attempts(value: str) -> None:
    with pytest.raises(ValueError):
        f2a.validate_persistent_path(value)


def test_rewrite_desktop_replaces_exec_and_drops_tryexec() -> None:
    desktop = (
        "[Desktop Entry]\n"
        "Version=1.0\n"
        "Type=Application\n"
        "Name=Sonic Robo Blast 2\n"
        "TryExec=srb2\n"
        "Exec=release.sh %U\n"
        "Icon=org.srb2.SRB2\n"
        "Terminal=false\n"
    )

    rewritten = f2a.rewrite_desktop(desktop, "org.srb2.SRB2")

    assert "Exec=AppRun %U\n" in rewritten
    assert "TryExec=" not in rewritten
    assert "Name=Sonic Robo Blast 2\n" in rewritten
    assert "Icon=org.srb2.SRB2\n" in rewritten


def test_rewrite_desktop_adds_missing_icon() -> None:
    rewritten = f2a.rewrite_desktop(
        "[Desktop Entry]\nType=Application\nName=Demo\nExec=demo\n",
        "org.example.Demo",
    )

    assert "Icon=org.example.Demo\n" in rewritten


def test_find_icon_prefers_largest_png(tmp_path: Path) -> None:
    icons = tmp_path / "share" / "icons" / "hicolor"
    for size in (48, 256, 128):
        path = icons / f"{size}x{size}" / "apps" / "org.example.Demo.png"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"png")
    svg = icons / "scalable" / "apps" / "org.example.Demo.svg"
    svg.parent.mkdir(parents=True)
    svg.write_text("<svg/>")

    found = f2a.find_icon(tmp_path, "org.example.Demo", "org.example.Demo")

    assert found == icons / "256x256" / "apps" / "org.example.Demo.png"


def test_resolve_command_uses_app_bin_path(tmp_path: Path) -> None:
    write_executable(tmp_path / "bin" / "release.sh", "#!/bin/sh\n")
    write_executable(tmp_path / "bin" / "aid", "#!/bin/sh\n")

    command, args = f2a.resolve_command("release.sh --flag", tmp_path)

    assert command == "/app/bin/release.sh"
    assert args == ("--flag",)


def test_generated_apprun_runs_in_sandbox_and_masks_secrets(
    tmp_path: Path,
) -> None:
    if shutil.which("bwrap") is None:
        pytest.skip("bwrap is required for sandbox integration test")

    app_files = tmp_path / "source-app"
    script = """\
#!/bin/sh
set -eu
printf 'arg=%s\\n' "$1"
cat /app/share/marker
printf 'public=%s\\n' "$(cat "$HOME/public")"
printf 'xdg_config=%s\\n' "$XDG_CONFIG_HOME"
printf 'xdg_cache=%s\\n' "$XDG_CACHE_HOME"
printf 'xdg_data=%s\\n' "$XDG_DATA_HOME"
printf 'xdg_state=%s\\n' "$XDG_STATE_HOME"
if cat "$HOME/.netrc" >/dev/null 2>&1; then
    echo LEAK_FILE
else
    echo SECRET_FILE_HIDDEN
fi
if cat "$HOME/.gnupg/secret" >/dev/null 2>&1; then
    echo LEAK_DIR
else
    echo SECRET_DIR_HIDDEN
fi
if cat "$HOME/.ssh/id_rsa" >/dev/null 2>&1; then
    echo LEAK_SSH
else
    echo SECRET_SSH_HIDDEN
fi
if cat "$HOME/.config/gh/hosts.yml" >/dev/null 2>&1; then
    echo LEAK_CONFIG_SECRET
else
    echo SECRET_CONFIG_HIDDEN
fi
printf 'env=%s\\n' "$GREETING"
if touch "$HOME/home-write-test" 2>/dev/null; then
    echo HOME_WRITABLE
else
    echo HOME_RO
fi
if touch "$XDG_CACHE_HOME/cache-test" 2>/dev/null; then
    echo CACHE_WRITABLE
fi
for d in "$XDG_CONFIG_HOME" "$XDG_DATA_HOME" "$XDG_STATE_HOME"; do
    touch "$d/xdg-test"
done
printf 'config-written\\n' > "$XDG_CONFIG_HOME/written-by-app"
mkdir -p "$HOME/.myapp"
printf 'saved\\n' > "$HOME/.myapp/save"
cat "$HOME/.myapp/save"
if [ -S "$XDG_RUNTIME_DIR/wayland-test" ]; then
    echo WAYLAND_VISIBLE
fi
printf 'dbus=%s\\n' "${DBUS_SESSION_BUS_ADDRESS-unset}"
"""
    write_executable(app_files / "bin" / "hello.sh", script)
    (app_files / "share").mkdir(parents=True)
    (app_files / "share" / "marker").write_text("marker-text\n")
    apps = app_files / "share" / "applications"
    apps.mkdir(parents=True)
    (apps / "org.example.Test.desktop").write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Demo\n"
        "Exec=hello.sh\n"
        "Icon=org.example.Test\n"
    )
    icons = app_files / "share" / "icons" / "hicolor" / "128x128" / "apps"
    icons.mkdir(parents=True)
    (icons / "org.example.Test.png").write_bytes(b"png")

    metadata_text = (
        "[Application]\n"
        "name=org.example.Test\n"
        "runtime=org.freedesktop.Platform/x86_64/24.08\n"
        "command=hello.sh\n"
        "\n"
        "[Context]\n"
        "shared=\n"
        "sockets=wayland;\n"
        "devices=all;\n"
        "persistent=.myapp;\n"
        "\n"
        "[Environment]\n"
        "GREETING=hello world\n"
    )
    home = tmp_path / "home"
    (home / ".gnupg").mkdir(parents=True)
    (home / ".gnupg" / "secret").write_text("private\n")
    (home / ".ssh").mkdir()
    (home / ".ssh" / "id_rsa").write_text("private key\n")
    (home / ".config" / "gh").mkdir(parents=True)
    (home / ".config" / "gh" / "hosts.yml").write_text("token\n")
    (home / ".netrc").write_text("token\n")
    (home / "public").write_text("public-text\n")
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.bind(str(runtime / "wayland-test"))
    try:
        appdir = tmp_path / "Demo.AppDir"
        f2a.assemble_appdir(
            f2a.parse_metadata(metadata_text),
            app_files,
            appdir,
            "x86_64",
            f2a.BuildOptions(),
        )
        env = os.environ.copy()
        for name in (
            "XDG_CONFIG_HOME",
            "XDG_CACHE_HOME",
            "XDG_DATA_HOME",
            "XDG_STATE_HOME",
        ):
            env.pop(name, None)
        env.update(
            {
                "HOME": str(home),
                "XDG_RUNTIME_DIR": str(runtime),
                "WAYLAND_DISPLAY": "wayland-test",
                "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/9999/bus",
            }
        )
        result = subprocess.run(
            [str(appdir / "AppRun"), "hello"],
            cwd=str(home),
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )
    finally:
        sock.close()

    assert result.returncode == 0, result.stderr
    assert "arg=hello" in result.stdout
    assert "marker-text" in result.stdout
    assert "public=public-text" in result.stdout
    assert "SECRET_FILE_HIDDEN" in result.stdout
    assert "SECRET_DIR_HIDDEN" in result.stdout
    assert "SECRET_SSH_HIDDEN" in result.stdout
    assert "SECRET_CONFIG_HIDDEN" in result.stdout
    assert "LEAK" not in result.stdout
    assert f"xdg_config={home / '.config'}" in result.stdout
    assert f"xdg_cache={home / '.cache'}" in result.stdout
    assert f"xdg_data={home / '.local' / 'share'}" in result.stdout
    assert f"xdg_state={home / '.local' / 'state'}" in result.stdout
    assert "env=hello world" in result.stdout
    assert "HOME_RO" in result.stdout
    assert "CACHE_WRITABLE" in result.stdout
    assert "WAYLAND_VISIBLE" in result.stdout
    assert "dbus=unset" in result.stdout
    assert not (home / "home-write-test").exists()
    assert (home / ".cache" / "cache-test").is_file()
    assert (home / ".config" / "xdg-test").is_file()
    assert (home / ".local" / "share" / "xdg-test").is_file()
    assert (home / ".local" / "state" / "xdg-test").is_file()
    assert (home / ".config" / "written-by-app").read_text() == "config-written\n"
    persisted = home / ".myapp" / "save"
    assert persisted.read_text() == "saved\n"
    assert not (home / ".var").exists()
    assert (appdir / "AppRun").stat().st_mode & 0o111
    assert (appdir / "org.example.Test.desktop").is_file()
    assert (appdir / "org.example.Test.png").is_file()


def test_generated_apprun_flatpak_layout_uses_var_app(tmp_path: Path) -> None:
    if shutil.which("bwrap") is None:
        pytest.skip("bwrap is required for sandbox integration test")

    app_files = tmp_path / "source-app"
    script = """\
#!/bin/sh
set -eu
printf 'config=%s\\n' "$XDG_CONFIG_HOME"
printf 'cache=%s\\n' "$XDG_CACHE_HOME"
printf 'data=%s\\n' "$XDG_DATA_HOME"
printf 'state=%s\\n' "$XDG_STATE_HOME"
touch "$XDG_CACHE_HOME/cache-test"
mkdir -p "$HOME/.myapp"
printf 'saved\\n' > "$HOME/.myapp/save"
if touch "$HOME/home-write-test" 2>/dev/null; then
    echo HOME_WRITABLE
else
    echo HOME_RO
fi
"""
    write_executable(app_files / "bin" / "hello.sh", script)
    apps = app_files / "share" / "applications"
    apps.mkdir(parents=True)
    (apps / "org.example.Flatpak.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Demo\nExec=hello.sh\n"
    )
    icons = app_files / "share" / "icons" / "hicolor" / "128x128" / "apps"
    icons.mkdir(parents=True)
    (icons / "org.example.Flatpak.png").write_bytes(b"png")
    metadata = f2a.parse_metadata(
        "[Application]\n"
        "name=org.example.Flatpak\n"
        "runtime=org.freedesktop.Platform/x86_64/24.08\n"
        "command=hello.sh\n"
        "\n"
        "[Context]\n"
        "persistent=.myapp;\n"
    )
    home = tmp_path / "home"
    home.mkdir()
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    appdir = tmp_path / "Flatpak.AppDir"
    f2a.assemble_appdir(
        metadata,
        app_files,
        appdir,
        "x86_64",
        f2a.BuildOptions(xdg_layout="flatpak"),
    )
    env = os.environ.copy()
    for name in (
        "XDG_CONFIG_HOME",
        "XDG_CACHE_HOME",
        "XDG_DATA_HOME",
        "XDG_STATE_HOME",
    ):
        env.pop(name, None)
    env.update({"HOME": str(home), "XDG_RUNTIME_DIR": str(runtime)})
    result = subprocess.run(
        [str(appdir / "AppRun")],
        cwd=str(home),
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    data_root = home / ".var" / "app" / "org.example.Flatpak"
    assert f"config={data_root / 'config'}" in result.stdout
    assert f"cache={data_root / 'cache'}" in result.stdout
    assert f"data={data_root / 'data'}" in result.stdout
    assert f"state={data_root / '.local' / 'state'}" in result.stdout
    assert "HOME_RO" in result.stdout
    assert (data_root / "cache" / "cache-test").is_file()
    assert (data_root / ".myapp" / "save").read_text() == "saved\n"
    assert not (home / ".myapp").exists()
    assert not (home / ".cache").exists()


def test_default_xdg_layout_is_host_xdg() -> None:
    args = f2a.parse_args(["org.example.Demo"])

    assert args.xdg_layout == "host-xdg"


def test_build_options_reject_unknown_xdg_layout(tmp_path: Path) -> None:
    app_files = tmp_path / "app"
    app_files.mkdir()
    metadata = f2a.parse_metadata(
        "[Application]\n"
        "name=org.example.Test\n"
        "runtime=org.freedesktop.Platform/x86_64/24.08\n"
        "command=demo\n"
    )

    with pytest.raises(ValueError, match="xdg layout"):
        f2a.assemble_appdir(
            metadata,
            app_files,
            tmp_path / "AppDir",
            "x86_64",
            f2a.BuildOptions(xdg_layout="invalid"),
        )


class _ExecCalled(Exception):
    pass


def make_fake_flatpak_tools(tmp_path: Path) -> tuple[Path, Path, Path]:
    app_root = tmp_path / "installed-app"
    app_files = app_root / "files"
    (app_files / "bin").mkdir(parents=True)
    write_executable(app_files / "bin" / "demo.sh", "#!/bin/sh\necho demo\n")
    applications = app_files / "share" / "applications"
    applications.mkdir(parents=True)
    (applications / "org.example.Demo.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Demo\nExec=demo.sh\n"
    )
    icons = app_files / "share" / "icons" / "hicolor" / "64x64" / "apps"
    icons.mkdir(parents=True)
    (icons / "org.example.Demo.png").write_bytes(b"png")
    metadata_file = tmp_path / "metadata.txt"
    metadata_file.write_text(
        "[Application]\n"
        "name=org.example.Demo\n"
        "runtime=org.freedesktop.Platform/x86_64/24.08\n"
        "command=demo.sh\n"
    )
    flatpak_log = tmp_path / "flatpak.log"
    appimagetool_log = tmp_path / "appimagetool.log"
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    fake_flatpak = fake_bin / "flatpak"
    fake_flatpak.write_text(
        "#!/bin/sh\n"
        "printf '%s\\n' \"$*\" >> " + shlex.quote(str(flatpak_log)) + "\n"
        'case "$1" in\n'
        "remote-add)\n"
        "    exit 0\n"
        "    ;;\n"
        "install)\n"
        "    printf 'FETCH=%s\\n' \"${FLATPAK_USER_DIR:-}\" >> "
        + shlex.quote(str(flatpak_log))
        + "\n"
        '    touch "$FLATPAK_USER_DIR/installed"\n'
        "    exit 0\n"
        "    ;;\n"
        "info)\n"
        '    if [ ! -f "${FLATPAK_USER_DIR:-/nonexistent}/installed" ]; then\n'
        "        echo 'error: not installed' >&2\n"
        "        exit 1\n"
        "    fi\n"
        '    case "$*" in\n'
        "    *--show-metadata*) cat " + shlex.quote(str(metadata_file)) + " ;;\n"
        "    *--show-location*) printf '%s\\n' " + shlex.quote(str(app_root)) + " ;;\n"
        "    *--show-ref*) echo 'app/org.example.Demo/x86_64/stable' ;;\n"
        "    esac\n"
        "    ;;\n"
        "esac\n"
    )
    fake_flatpak.chmod(0o755)
    fake_appimagetool = fake_bin / "appimagetool"
    fake_appimagetool.write_text(
        "#!/bin/sh\n"
        "printf '%s\\n' \"$*\" >> " + shlex.quote(str(appimagetool_log)) + "\n"
        "last=\n"
        'for arg in "$@"; do last=$arg; done\n'
        "cat > \"$last\" <<'EOF'\n"
        "#!/bin/sh\n"
        "printf 'APPIMAGE args:%s\\n' \"$*\"\n"
        "EOF\n"
        'chmod +x "$last"\n'
    )
    fake_appimagetool.chmod(0o755)
    return fake_bin, flatpak_log, appimagetool_log


def test_main_fetches_missing_app_into_temporary_flatpak_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_bin, log_file, _ = make_fake_flatpak_tools(tmp_path)
    monkeypatch.setenv("PATH", f"{fake_bin}:{os.environ['PATH']}")
    monkeypatch.delenv("FLATPAK_USER_DIR", raising=False)

    appdir = tmp_path / "Demo.AppDir"
    result = f2a.main(["--no-package", "--appdir", str(appdir), "org.example.Demo"])

    assert result == 0
    log_text = log_file.read_text()
    assert "remote-add --user --if-not-exists flathub" in log_text
    assert (
        "install --user -y --noninteractive --no-deps --no-related "
        "flathub org.example.Demo"
    ) in log_text
    fetch_lines = [
        line.split("=", 1)[1]
        for line in log_text.splitlines()
        if line.startswith("FETCH=")
    ]
    assert fetch_lines
    assert all(not Path(line).exists() for line in fetch_lines)
    assert (appdir / "AppRun").is_file()
    assert (appdir / "org.example.Demo.desktop").is_file()


def test_install_reuse_and_reexec_with_matching_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_bin, flatpak_log, appimagetool_log = make_fake_flatpak_tools(tmp_path)
    monkeypatch.setenv("PATH", f"{fake_bin}:{os.environ['PATH']}")
    monkeypatch.delenv("FLATPAK_USER_DIR", raising=False)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    calls: list[tuple[str, list[str]]] = []

    def fake_execv(path: str, argv: list[str]) -> None:
        calls.append((path, argv))
        raise _ExecCalled

    monkeypatch.setattr(f2a.os, "execv", fake_execv)

    result = f2a.main(["--install-only", "org.example.Demo"])

    output = home / ".local" / "bin" / "org.example.Demo-x86_64.AppImage"
    assert result == 0
    assert output.is_file()
    assert os.access(output, os.X_OK)
    assert calls == []
    assert "install --user -y --noninteractive --no-deps --no-related" in (
        flatpak_log.read_text()
    )
    flatpak_before = flatpak_log.read_text()
    build_before = appimagetool_log.read_text()

    assert f2a.main(["--no-run", "org.example.Demo"]) == 0
    assert calls == []
    assert flatpak_log.read_text() == flatpak_before
    assert appimagetool_log.read_text() == build_before

    with pytest.raises(_ExecCalled):
        f2a.main(["org.example.Demo", "--", "-win"])
    assert calls == [(str(output), [str(output), "-win"])]
    assert flatpak_log.read_text() == flatpak_before
    assert appimagetool_log.read_text() == build_before

    with pytest.raises(_ExecCalled):
        f2a.main(["--home-rw", "org.example.Demo"])
    assert len(calls) == 2
    assert calls[1] == (str(output), [str(output)])
    assert flatpak_log.read_text() != flatpak_before
    assert appimagetool_log.read_text() != build_before

    flatpak_before = flatpak_log.read_text()
    build_before = appimagetool_log.read_text()
    assert f2a.main(["--install-only", "--xdg-layout=flatpak", "org.example.Demo"]) == 0
    assert len(calls) == 2
    assert flatpak_log.read_text() != flatpak_before
    assert appimagetool_log.read_text() != build_before


@pytest.mark.parametrize("flag", ["--no-run", "--install-only"])
def test_no_run_flag_aliases(flag: str) -> None:
    args = f2a.parse_args([flag, "org.example.Demo"])

    assert args.no_run is True


def test_bundle_missing_libs_copies_only_runtime_dependencies(
    tmp_path: Path,
) -> None:
    if shutil.which("cc") is None:
        pytest.skip("cc is required to build a test executable")

    runtime_files = tmp_path / "runtime" / "files"
    runtime_libdir = runtime_files / "lib" / "x86_64-linux-gnu"
    runtime_libdir.mkdir(parents=True)
    library_source = tmp_path / "lib.c"
    library_source.write_text("int f(void) { return 7; }\n")
    subprocess.run(
        [
            "cc",
            "-shared",
            "-fPIC",
            "-Wl,-soname,libf2atest.so.1",
            "-o",
            str(runtime_libdir / "libf2atest.so.1"),
            str(library_source),
        ],
        check=True,
    )
    app_files = tmp_path / "app"
    (app_files / "bin").mkdir(parents=True)
    subprocess.run(
        [
            "cc",
            "-x",
            "c",
            "-",
            "-o",
            str(app_files / "bin" / "demo"),
            "-L",
            str(runtime_libdir),
            "-Wl,--no-as-needed",
            "-l:libf2atest.so.1",
        ],
        input="int f(void); int main(void) { return f() == 7 ? 0 : 1; }\n",
        text=True,
        check=True,
    )

    copied = f2a.bundle_missing_libs(app_files, runtime_files)

    assert copied == ("libf2atest.so.1",)
    assert (app_files / ".f2a-libs" / "libf2atest.so.1").is_file()
    assert not (app_files / ".f2a-libs" / "libc.so.6").exists()
    run = subprocess.run(
        [str(app_files / "bin" / "demo")],
        env={
            **os.environ,
            "LD_LIBRARY_PATH": str(app_files / ".f2a-libs"),
        },
        check=False,
    )
    assert run.returncode == 0


def test_home_rw_option_enables_home_writes(tmp_path: Path) -> None:
    if shutil.which("bwrap") is None:
        pytest.skip("bwrap is required for sandbox integration test")

    app_files = tmp_path / "app-src"
    write_executable(
        app_files / "bin" / "writehome",
        "#!/bin/sh\n"
        'if touch "$HOME/written-by-app"; then echo WRITABLE; else echo DENIED; fi\n',
    )
    apps = app_files / "share" / "applications"
    apps.mkdir(parents=True)
    (apps / "org.example.Write.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Write\nExec=writehome\n"
    )
    icons = app_files / "share" / "icons" / "hicolor" / "128x128" / "apps"
    icons.mkdir(parents=True)
    (icons / "org.example.Write.png").write_bytes(b"png")
    metadata = f2a.parse_metadata(
        "[Application]\n"
        "name=org.example.Write\n"
        "runtime=org.freedesktop.Platform/x86_64/24.08\n"
        "command=writehome\n"
    )
    home = tmp_path / "home"
    home.mkdir()
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    appdir = tmp_path / "Write.AppDir"
    f2a.assemble_appdir(
        metadata,
        app_files,
        appdir,
        "x86_64",
        f2a.BuildOptions(home_rw=True),
    )
    env = os.environ.copy()
    env.update({"HOME": str(home), "XDG_RUNTIME_DIR": str(runtime)})
    result = subprocess.run(
        [str(appdir / "AppRun")],
        cwd=str(home),
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "WRITABLE" in result.stdout
    assert (home / "written-by-app").exists()
