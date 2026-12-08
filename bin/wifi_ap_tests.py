#!/usr/bin/env pytest
"""Tests for the ``wifi-ap`` access-point helper."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
from io import StringIO
from pathlib import Path

import pytest

IW_SCAN = """\
BSS 3c:37:12:aa:bb:cc(on wlan0) -- associated
\tsignal: -52.00 dBm
\tcapability: ESS Privacy SpectrumMgmt (0x1111)
\tSSID: HomeNet
\tRSN:
\t\t * Version: 1
\t\t * Group cipher: CCMP
\t\t * Pairwise ciphers: CCMP
\t\t * Authentication suites: PSK SAE
BSS 02:00:00:00:00:02(on wlan0)
\tsignal: -67.00 dBm
\tcapability: ESS Privacy (0x0411)
\tSSID: LegacyWPA
\tWPA:
\t\t * Version: 1
\t\t * Authentication suites: PSK
BSS de:ad:be:ef:00:01(on wlan0)
\tsignal: -70.00 dBm
\tcapability: ESS Privacy (0x0411)
\tSSID:
BSS 00:11:22:33:44:55(on wlan0)
\tsignal: -79.00 dBm
\tcapability: ESS Privacy (0x0411)
\tSSID: CoffeeShop
\tRSN:
\t\t * Version: 1
\t\t * Authentication suites: PSK
BSS 02:00:00:00:00:03(on wlan0)
\tsignal: -83.00 dBm
\tcapability: ESS Privacy (0x0411)
\tSSID: OldRouter
BSS aa:bb:cc:00:11:22(on wlan0)
\tsignal: -88.00 dBm
\tcapability: ESS (0x0401)
\tSSID: OpenGuest
"""

NMCLI_SCAN = """\
BSSID:3C:37:12:AA:BB:CC
SIGNAL:78
SECURITY:WPA2
SSID:HomeNet

BSSID:00:11:22:33:44:55
SIGNAL:40
SECURITY:--
SSID:CoffeeShop

BSSID:DE:AD:BE:EF:00:01
SIGNAL:60
SECURITY:WPA3
SSID:
"""


@pytest.fixture
def wifi_ap(load_script):
    return load_script("wifi-ap")


@pytest.fixture
def fake_tools(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """Create stand-ins for nmcli/iw/ip/sudo and return the PATH environment."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()

    (bin_dir / "sudo").write_text('#!/bin/sh\nexec "$@"\n')

    (bin_dir / "ip").write_text(
        "#!/bin/sh\n"
        'case " $* " in\n'
        '  *" route show default "*) echo "default via 192.168.1.1 dev eth0 proto dhcp metric 100";;\n'
        "esac\n"
        "exit 0\n"
    )

    (bin_dir / "iw").write_text(
        "#!/bin/sh\n"
        'case " $* " in\n'
        '  *" link "*) printf "Connected to 3c:37:12:aa:bb:cc\\n\\tsignal: -52 dBm\\n";;\n'
        "  *) cat <<'EOF'\n" + IW_SCAN + "EOF\n" + ";;\n"
        "esac\n"
    )

    (bin_dir / "nmcli").write_text(
        "#!/bin/sh\n"
        '[ -n "${FAKE_NMCLI_LOG:-}" ] && printf "%s\\n" "$*" >> "$FAKE_NMCLI_LOG"\n'
        'case " $* " in\n'
        '  *" device status "*) echo "wlan0:wifi";;\n'
        '  *" -g IP4.ADDRESS device show wlan0 "*) echo "192.168.1.5/24";;\n'
        '  *" device show wlan0 "*) printf "GENERAL.STATE:100 (connected)\\nGENERAL.CONNECTION:wifi-ap\\nIP4.ADDRESS[1]:192.168.1.5/24\\n";;\n'
        '  *" connection show wifi-ap "*) echo "HomeNet";;\n'
        '  *" connection show --active "*) echo "wifi-ap";;\n'
        "  *\" device wifi list \"*) cat <<'EOF'\n" + NMCLI_SCAN + "EOF\n" + ";;\n"
        "esac\n"
        "exit 0\n"
    )

    for tool in bin_dir.iterdir():
        tool.chmod(0o755)

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    env["NO_COLOR"] = "1"
    return bin_dir, env


def run_script(
    script: Path, env: dict[str, str], *args: str
) -> subprocess.CompletedProcess[str]:
    """Run a helper script with the current interpreter."""
    return subprocess.run(
        [sys.executable, str(script), *args],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def test_parse_iw_scan_fields(wifi_ap) -> None:
    aps = wifi_ap.parse_iw_scan(IW_SCAN)

    assert [(ap.ssid, ap.bssid, ap.signal, ap.security) for ap in aps] == [
        ("HomeNet", "3c:37:12:aa:bb:cc", -52, "WPA2/WPA3"),
        ("LegacyWPA", "02:00:00:00:00:02", -67, "WPA"),
        ("", "de:ad:be:ef:00:01", -70, "WEP"),
        ("CoffeeShop", "00:11:22:33:44:55", -79, "WPA2"),
        ("OldRouter", "02:00:00:00:00:03", -83, "WEP"),
        ("OpenGuest", "aa:bb:cc:00:11:22", -88, "open"),
    ]


@pytest.mark.parametrize(
    ("auth_suite", "expected"),
    [
        ("PSK", "WPA2"),
        ("SAE", "WPA3"),
        ("PSK SAE", "WPA2/WPA3"),
        ("EAP", "WPA2"),
    ],
)
def test_parse_iw_rsn_authentication_suites(
    wifi_ap, auth_suite: str, expected: str
) -> None:
    scan = (
        "BSS 02:00:00:00:00:01(on wlan0)\n"
        "\tsignal: -60.00 dBm\n"
        "\tSSID: Example\n"
        "\tRSN:\n"
        f"\t\t * Authentication suites: {auth_suite}\n"
    )

    [ap] = wifi_ap.parse_iw_scan(scan)

    assert ap.security == expected


def test_parse_iw_scan_hidden_ssid_is_blank(wifi_ap) -> None:
    scan = "BSS 02:00:00:00:00:01(on wlan0)\n\tsignal: -60.00 dBm\n\tSSID:\n"

    [ap] = wifi_ap.parse_iw_scan(scan)

    assert ap.ssid == ""
    assert ap.label == "<hidden>"


def test_parse_nmcli_scan_converts_percent_to_dbm(wifi_ap) -> None:
    aps = wifi_ap.parse_nmcli_scan(NMCLI_SCAN)

    assert [(ap.ssid, ap.bssid, ap.signal, ap.security) for ap in aps] == [
        ("HomeNet", "3C:37:12:AA:BB:CC", -61, "WPA2"),
        ("CoffeeShop", "00:11:22:33:44:55", -80, "open"),
        ("", "DE:AD:BE:EF:00:01", -70, "WPA3"),
    ]


def test_parse_nmcli_scan_treats_double_dash_as_hidden(wifi_ap) -> None:
    scan = "BSSID:DE:AD:BE:EF:00:01\nSIGNAL:50\nSECURITY:WPA2\nSSID:--\n"

    [ap] = wifi_ap.parse_nmcli_scan(scan)

    assert ap.hidden
    assert ap.label == "<hidden>"


def test_sort_access_points_puts_strongest_first_and_unknown_last(wifi_ap) -> None:
    weak = wifi_ap.AccessPoint("weak", "02:00:00:00:00:01", -88, "WPA2")
    strong = wifi_ap.AccessPoint("strong", "02:00:00:00:00:02", -52, "WPA2")
    unknown = wifi_ap.AccessPoint("unknown", "02:00:00:00:00:03", None, "WPA2")
    medium = wifi_ap.AccessPoint("medium", "02:00:00:00:00:04", -70, "WPA2")

    assert wifi_ap.sort_access_points([weak, unknown, strong, medium]) == [
        strong,
        medium,
        weak,
        unknown,
    ]


def test_select_access_point_does_not_prompt_for_one_match(wifi_ap) -> None:
    ap = wifi_ap.AccessPoint("HomeNet", "3c:37:12:aa:bb:cc", -52, "WPA2")
    ui = wifi_ap.UI(out=StringIO(), err=StringIO())

    assert wifi_ap.select_access_point([ap], "AP", ui) == ap


def test_select_access_point_pick_false_chooses_the_first(wifi_ap) -> None:
    first = wifi_ap.AccessPoint("HomeNet", "3c:37:12:aa:bb:cc", -52, "WPA2")
    second = wifi_ap.AccessPoint("CoffeeShop", "00:11:22:33:44:55", -79, "WPA2")
    ui = wifi_ap.UI(out=StringIO(), err=StringIO())

    assert wifi_ap.select_access_point([first, second], "AP", ui, pick=False) == first


@pytest.mark.parametrize(
    ("signal", "expected"),
    [
        (None, "?"),
        (-52, "-52 dBm"),
        (-100, "-100 dBm"),
    ],
)
def test_signal_cell(wifi_ap, signal: int | None, expected: str) -> None:
    assert wifi_ap.signal_cell(signal) == (
        expected if signal is None else f"{expected} {wifi_ap.signal_meter(signal)}"
    )


@pytest.mark.parametrize(
    ("signal", "expected"),
    [
        (-50, "████"),
        (-60, "███░"),
        (-70, "██░░"),
        (-80, "██░░"),
        (-90, "█░░░"),
        (-100, "░░░░"),
        (None, "????"),
    ],
)
def test_signal_meter_boundaries(wifi_ap, signal: int | None, expected: str) -> None:
    assert wifi_ap.signal_meter(signal) == expected


def test_format_table_aligns_columns(wifi_ap) -> None:
    aps = [
        wifi_ap.AccessPoint("HomeNet", "3c:37:12:aa:bb:cc", -52, "WPA2/WPA3"),
        wifi_ap.AccessPoint("CoffeeShop", "00:11:22:33:44:55", -79, "WPA2"),
        wifi_ap.AccessPoint("OpenGuest", "aa:bb:cc:00:11:22", -88, "open"),
    ]

    assert wifi_ap.format_table(aps) == (
        "SSID        SIGNAL        SECURITY   BSSID\n"
        "HomeNet     -52 dBm ████  WPA2/WPA3  3c:37:12:aa:bb:cc\n"
        "CoffeeShop  -79 dBm ██░░  WPA2       00:11:22:33:44:55\n"
        "OpenGuest   -88 dBm █░░░  open       aa:bb:cc:00:11:22\n"
    )


def test_format_tsv_is_stable_for_scripts(wifi_ap) -> None:
    aps = [
        wifi_ap.AccessPoint("HomeNet", "3c:37:12:aa:bb:cc", -52, "WPA2/WPA3"),
        wifi_ap.AccessPoint("", "de:ad:be:ef:00:01", None, "WPA2"),
    ]

    assert wifi_ap.format_tsv(aps) == (
        "SSID\tSIGNAL_DBM\tSECURITY\tBSSID\n"
        "HomeNet\t-52\tWPA2/WPA3\t3c:37:12:aa:bb:cc\n"
        "<hidden>\t?\tWPA2\tde:ad:be:ef:00:01\n"
    )


def test_config_from_env_reads_every_setting(wifi_ap) -> None:
    cfg = wifi_ap.Config.from_env(
        {
            "WIFI_AP_SSID": "HomeNet",
            "WIFI_AP_PSK": "secret",
            "WIFI_AP_BSSID": "3c:37:12:aa:bb:cc",
            "WIFI_AP_IFACE": "wlan0",
            "WIFI_AP_GATEWAY": "10.0.0.1",
            "WIFI_AP_PROFILE": "home",
            "WIFI_AP_CLIENT_IP": "192.168.1.5/24",
            "WIFI_AP_USER": "admin",
            "WIFI_AP_PORT": "2222",
            "WIFI_AP_WAIT_SECS": "5",
            "WIFI_PICK": "0",
        }
    )

    assert cfg == wifi_ap.Config(
        ssid="HomeNet",
        psk="secret",
        bssid="3c:37:12:aa:bb:cc",
        iface="wlan0",
        gateway="10.0.0.1",
        port=2222,
        profile="home",
        client_ip="192.168.1.5/24",
        user="admin",
        wait_secs=5,
        pick=False,
    )


def test_config_from_env_defaults(wifi_ap) -> None:
    cfg = wifi_ap.Config.from_env({})

    assert cfg == wifi_ap.Config(
        ssid="",
        psk="",
        bssid="",
        iface="",
        gateway="10.10.10.10",
        port=22,
        profile="wifi-ap",
        client_ip="",
        user="root",
        wait_secs=60,
        pick=True,
    )


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        ("WIFI_AP_PORT", "ssh", "WIFI_AP_PORT must be an integer"),
        ("WIFI_AP_PORT", "70000", "WIFI_AP_PORT must be between 1 and 65535"),
        ("WIFI_AP_WAIT_SECS", "-1", "WIFI_AP_WAIT_SECS must be >= 0"),
    ],
)
def test_config_from_env_rejects_bad_numbers(
    wifi_ap, name: str, value: str, message: str
) -> None:
    with pytest.raises(wifi_ap.WifiError, match=message):
        wifi_ap.Config.from_env({name: value})


def test_connection_settings_keep_the_default_route(wifi_ap) -> None:
    cfg = wifi_ap.Config(profile="wifi-ap")
    ap = wifi_ap.AccessPoint("HomeNet", "3c:37:12:aa:bb:cc", -52, "WPA2")

    settings = dict(wifi_ap.connection_settings(cfg, ap, "HomeNet", "hunter2", "wlan0"))

    assert settings["connection.interface-name"] == "wlan0"
    assert settings["802-11-wireless.ssid"] == "HomeNet"
    assert settings["802-11-wireless.bssid"] == "3c:37:12:aa:bb:cc"
    assert settings["wifi-sec.key-mgmt"] == "wpa-psk"
    assert settings["wifi-sec.psk"] == "hunter2"
    assert settings["ipv4.method"] == "auto"
    assert settings["ipv4.never-default"] == "yes"
    assert settings["ipv6.never-default"] == "yes"
    assert "ipv4.addresses" not in settings


def test_connection_settings_for_wpa3_use_sae(wifi_ap) -> None:
    cfg = wifi_ap.Config(profile="wifi-ap")
    ap = wifi_ap.AccessPoint("NewNet", "02:00:00:00:00:01", -55, "WPA3")

    settings = dict(wifi_ap.connection_settings(cfg, ap, "NewNet", "hunter2", "wlan0"))

    assert settings["wifi-sec.key-mgmt"] == "sae"
    assert settings["wifi-sec.psk"] == "hunter2"


def test_connection_settings_for_open_network_clear_psk(wifi_ap) -> None:
    cfg = wifi_ap.Config(profile="wifi-ap")
    ap = wifi_ap.AccessPoint("OpenGuest", "aa:bb:cc:00:11:22", -88, "open")

    settings = dict(wifi_ap.connection_settings(cfg, ap, "OpenGuest", "", "wlan0"))

    assert settings["wifi-sec.key-mgmt"] == "none"
    assert settings["wifi-sec.psk"] == ""


def test_connection_settings_honor_static_client_address(wifi_ap) -> None:
    cfg = wifi_ap.Config(profile="wifi-ap", client_ip="192.168.1.5/24")
    ap = wifi_ap.AccessPoint("HomeNet", "3c:37:12:aa:bb:cc", -52, "WPA2")

    settings = dict(wifi_ap.connection_settings(cfg, ap, "HomeNet", "hunter2", "wlan0"))

    assert settings["ipv4.method"] == "manual"
    assert settings["ipv4.addresses"] == "192.168.1.5/24"


def test_connection_settings_mark_hidden_networks(wifi_ap) -> None:
    cfg = wifi_ap.Config(profile="wifi-ap", ssid="HiddenNet")
    ap = wifi_ap.AccessPoint("", "de:ad:be:ef:00:01", -70, "WPA2")

    settings = dict(
        wifi_ap.connection_settings(cfg, ap, "HiddenNet", "hunter2", "wlan0")
    )

    assert settings["802-11-wireless.hidden"] == "yes"


def test_parse_device_status_reads_nmcli_terse_output(wifi_ap) -> None:
    text = (
        "GENERAL.STATE:100 (connected)\n"
        "GENERAL.CONNECTION:wifi-ap\n"
        "IP4.ADDRESS[1]:192.168.1.5/24\n"
    )

    assert wifi_ap.parse_device_status(text) == {
        "GENERAL.STATE": "100 (connected)",
        "GENERAL.CONNECTION": "wifi-ap",
        "IP4.ADDRESS[1]": "192.168.1.5/24",
    }


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("100 (connected)", "connected"),
        ("30 (disconnected)", "disconnected"),
        ("", ""),
        ("unknown", "unknown"),
    ],
)
def test_short_state(wifi_ap, raw: str, expected: str) -> None:
    assert wifi_ap.short_state(raw) == expected


def test_parse_default_route_returns_the_first_device(wifi_ap) -> None:
    text = (
        "default via 192.168.1.1 dev eth0 proto dhcp metric 100\n"
        "default via 10.0.0.1 dev wlan0 metric 600\n"
    )

    assert wifi_ap.parse_default_route(text) == "eth0"


def test_port_open_detects_a_listening_socket(wifi_ap) -> None:
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = server.getsockname()[1]

        assert wifi_ap.port_open("127.0.0.1", port, timeout=0.5) is True

    assert wifi_ap.port_open("127.0.0.1", port, timeout=0.5) is False


def test_wait_for_gateway_reaches_a_listening_socket(wifi_ap) -> None:
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = server.getsockname()[1]
        cfg = wifi_ap.Config(gateway="127.0.0.1", port=port, user="admin", wait_secs=2)
        ui = wifi_ap.UI(out=StringIO(), err=StringIO())

        wifi_ap.wait_for_gateway(cfg, ui)

    assert "gateway reachable: ssh admin@127.0.0.1" in ui.err.getvalue()


def test_find_tsv_uses_iw_results(wifi_ap, fake_tools) -> None:
    _, env = fake_tools

    result = run_script(Path(wifi_ap.__file__), env, "find", "--tsv")

    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "SSID\tSIGNAL_DBM\tSECURITY\tBSSID\n"
        "HomeNet\t-52\tWPA2/WPA3\t3c:37:12:aa:bb:cc\n"
        "LegacyWPA\t-67\tWPA\t02:00:00:00:00:02\n"
        "<hidden>\t-70\tWEP\tde:ad:be:ef:00:01\n"
        "CoffeeShop\t-79\tWPA2\t00:11:22:33:44:55\n"
        "OldRouter\t-83\tWEP\t02:00:00:00:00:03\n"
        "OpenGuest\t-88\topen\taa:bb:cc:00:11:22\n"
    )


def test_status_tsv_reports_route_and_gateway(wifi_ap, fake_tools) -> None:
    _, env = fake_tools
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = server.getsockname()[1]
        env["WIFI_AP_GATEWAY"] = "127.0.0.1"
        env["WIFI_AP_PORT"] = str(port)

        result = run_script(Path(wifi_ap.__file__), env, "status", "--tsv")

    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "interface\twlan0\n"
        "state\tconnected\n"
        "profile\twifi-ap\n"
        "ssid\tHomeNet\n"
        "signal\t-52 dBm\n"
        "address\t192.168.1.5/24\n"
        f"gateway\t127.0.0.1:{port} reachable\n"
        "default\teth0 (preserved)\n"
    )


def test_find_accepts_an_ssid_after_the_subcommand(wifi_ap, fake_tools) -> None:
    _, env = fake_tools

    result = run_script(Path(wifi_ap.__file__), env, "find", "--tsv", "CoffeeShop")

    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "SSID\tSIGNAL_DBM\tSECURITY\tBSSID\nCoffeeShop\t-79\tWPA2\t00:11:22:33:44:55\n"
    )


def test_connect_joins_an_open_network_by_ssid(
    wifi_ap, fake_tools, tmp_path: Path
) -> None:
    _, env = fake_tools
    log_path = tmp_path / "nmcli.log"
    env["FAKE_NMCLI_LOG"] = str(log_path)

    result = run_script(
        Path(wifi_ap.__file__), env, "connect", "--no-wait", "OpenGuest"
    )

    assert result.returncode == 0, result.stderr
    assert "connected to 'OpenGuest'" in result.stderr
    assert "default route left untouched" in result.stderr

    calls = log_path.read_text().splitlines()
    modify = next(call for call in calls if "connection modify wifi-ap" in call)
    assert "802-11-wireless.ssid OpenGuest" in modify
    assert "802-11-wireless.bssid aa:bb:cc:00:11:22" in modify
    assert "wifi-sec.key-mgmt none" in modify
    assert "ipv4.never-default yes" in modify
    assert "ipv6.never-default yes" in modify


def test_verbose_logging_redacts_the_passphrase(wifi_ap, fake_tools) -> None:
    _, env = fake_tools
    env["WIFI_AP_PSK"] = "hunter2"

    result = run_script(
        Path(wifi_ap.__file__), env, "-v", "connect", "--no-wait", "HomeNet"
    )

    assert result.returncode == 0, result.stderr
    assert "wifi-sec.psk" in result.stderr
    assert "hunter2" not in result.stderr
