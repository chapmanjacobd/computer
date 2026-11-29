#!/usr/bin/env pytest

"""Tests for the Btrfs send-stream parser in ``btrfs.snapshots.diff.py``."""

import os
import struct
import time
from collections import OrderedDict

import pytest

HEADER = struct.pack("<12scI", b"btrfs-stream", b"\0", 1)
UUID = "00112233445566778899aabbccddeeff"


@pytest.fixture
def btrfs(load_script):
    return load_script("btrfs.snapshots.diff.py")


def tlv_attr(btrfs, name, payload):
    attr_id = btrfs.BtrfsStream.send_attrs.index(name)
    return struct.pack("<HH", attr_id, len(payload)) + payload


def string_attr(btrfs, name, value):
    return tlv_attr(btrfs, name, value.encode())


def u64_attr(btrfs, name, value):
    return tlv_attr(btrfs, name, struct.pack("<Q", value))


def uuid_attr(btrfs, name, value):
    return tlv_attr(btrfs, name, bytes.fromhex(value))


def timespec_attr(btrfs, name, seconds, nanoseconds):
    return tlv_attr(btrfs, name, struct.pack("<QL", seconds, nanoseconds))


def make_command(btrfs, name, payload=b""):
    command_id = btrfs.BtrfsStream.send_cmds.index(name)
    return struct.pack("<IHI", len(payload), command_id, 0) + payload


def make_stream(btrfs, *commands, end=True):
    data = HEADER + b"".join(commands)
    if end:
        data += make_command(btrfs, "BTRFS_SEND_C_END")
    return data


def write_stream(tmp_path, data):
    path = tmp_path / "stream"
    path.write_bytes(data)
    return path


def command_cases(btrfs):
    return {
        "mkfile": (
            make_command(
                btrfs,
                "BTRFS_SEND_C_MKFILE",
                string_attr(btrfs, "BTRFS_SEND_A_PATH", "file.txt"),
            ),
            {"command": "mkfile", "path": "file.txt"},
            "file.txt",
        ),
        "mkdir": (
            make_command(
                btrfs,
                "BTRFS_SEND_C_MKDIR",
                string_attr(btrfs, "BTRFS_SEND_A_PATH", "dir"),
            ),
            {"command": "mkdir", "path": "dir"},
            "dir",
        ),
        "rename": (
            make_command(
                btrfs,
                "BTRFS_SEND_C_RENAME",
                string_attr(btrfs, "BTRFS_SEND_A_PATH", "old")
                + string_attr(btrfs, "BTRFS_SEND_A_PATH_TO", "new"),
            ),
            {"command": "rename", "path": "old", "path_to": "new"},
            "old",
        ),
        "symlink": (
            make_command(
                btrfs,
                "BTRFS_SEND_C_SYMLINK",
                string_attr(btrfs, "BTRFS_SEND_A_PATH", "link")
                + u64_attr(btrfs, "BTRFS_SEND_A_INO", 7)
                + string_attr(btrfs, "BTRFS_SEND_A_PATH_LINK", "target"),
            ),
            {"command": "symlink", "path_link": "target", "inode": 7},
            "link",
        ),
        "utimes": (
            make_command(
                btrfs,
                "BTRFS_SEND_C_UTIMES",
                string_attr(btrfs, "BTRFS_SEND_A_PATH", "file")
                + timespec_attr(btrfs, "BTRFS_SEND_A_ATIME", 100, 500000000)
                + timespec_attr(btrfs, "BTRFS_SEND_A_MTIME", 200, 250000000)
                + timespec_attr(btrfs, "BTRFS_SEND_A_CTIME", 300, 0),
            ),
            {
                "command": "utimes",
                "path": "file",
                "atime": 100.5,
                "mtime": 200.25,
                "ctime": 300.0,
            },
            "file",
        ),
        "truncate": (
            make_command(
                btrfs,
                "BTRFS_SEND_C_TRUNCATE",
                string_attr(btrfs, "BTRFS_SEND_A_PATH", "file")
                + u64_attr(btrfs, "BTRFS_SEND_A_SIZE", 4096),
            ),
            {"command": "truncate", "path": "file", "to_size": 4096},
            "file",
        ),
        "write": (
            make_command(
                btrfs,
                "BTRFS_SEND_C_WRITE",
                string_attr(btrfs, "BTRFS_SEND_A_PATH", "file")
                + u64_attr(btrfs, "BTRFS_SEND_A_FILE_OFFSET", 10)
                + tlv_attr(btrfs, "BTRFS_SEND_A_DATA", b"abc"),
            ),
            {
                "command": "write",
                "path": "file",
                "file_offset": 10,
                "data": (97, 98, 99),
            },
            "file",
        ),
        "subvol": (
            make_command(
                btrfs,
                "BTRFS_SEND_C_SUBVOL",
                string_attr(btrfs, "BTRFS_SEND_A_PATH", "")
                + uuid_attr(btrfs, "BTRFS_SEND_A_UUID", UUID)
                + u64_attr(btrfs, "BTRFS_SEND_A_CTRANSID", 42),
            ),
            {
                "command": "subvol",
                "path": "",
                "uuid": UUID,
                "ctrans_id": 42,
            },
            "",
        ),
        "set_xattr": (
            make_command(
                btrfs,
                "BTRFS_SEND_C_SET_XATTR",
                string_attr(btrfs, "BTRFS_SEND_A_PATH", "file")
                + string_attr(btrfs, "BTRFS_SEND_A_XATTR_NAME", "user.x")
                + tlv_attr(btrfs, "BTRFS_SEND_A_XATTR_DATA", b"\x01\x02"),
            ),
            {
                "command": "set_xattr",
                "path": "file",
                "xattr_name": "user.x",
                "xattr_data": (1, 2),
            },
            "file",
        ),
        "link": (
            make_command(
                btrfs,
                "BTRFS_SEND_C_LINK",
                string_attr(btrfs, "BTRFS_SEND_A_PATH", "link")
                + string_attr(btrfs, "BTRFS_SEND_A_PATH_LINK", "target"),
            ),
            {"command": "link", "path": "link", "path_link": "target"},
            "link",
        ),
        "mkfifo": (
            make_command(
                btrfs,
                "BTRFS_SEND_C_MKFIFO",
                string_attr(btrfs, "BTRFS_SEND_A_PATH", "fifo")
                + u64_attr(btrfs, "BTRFS_SEND_A_INO", 5)
                + u64_attr(btrfs, "BTRFS_SEND_A_RDEV", 6)
                + u64_attr(btrfs, "BTRFS_SEND_A_MODE", 0o600),
            ),
            {"command": "mkfifo", "ino": 5, "path": "fifo", "rdev": 6},
            "fifo",
        ),
        "snapshot": (
            make_command(
                btrfs,
                "BTRFS_SEND_C_SNAPSHOT",
                string_attr(btrfs, "BTRFS_SEND_A_PATH", "snap")
                + uuid_attr(btrfs, "BTRFS_SEND_A_UUID", UUID)
                + u64_attr(btrfs, "BTRFS_SEND_A_CTRANSID", 42)
                + uuid_attr(
                    btrfs,
                    "BTRFS_SEND_A_CLONE_UUID",
                    "ffeeddccbbaa99887766554433221100",
                )
                + u64_attr(btrfs, "BTRFS_SEND_A_CLONE_CTRANSID", 7),
            ),
            {
                "command": "snapshot",
                "path": "snap",
                "uuid": UUID,
                "ctransid": 42,
                "clone_uuid": "ffeeddccbbaa99887766554433221100",
                "clone_ctransid": 7,
            },
            "snap",
        ),
        "mknod": (
            make_command(
                btrfs,
                "BTRFS_SEND_C_MKNOD",
                string_attr(btrfs, "BTRFS_SEND_A_PATH", "node")
                + u64_attr(btrfs, "BTRFS_SEND_A_MODE", 0o644)
                + u64_attr(btrfs, "BTRFS_SEND_A_RDEV", 3),
            ),
            {"command": "mknod", "path": "node", "mode": 0o644, "rdev": 3},
            None,
        ),
        "remove_xattr": (
            make_command(
                btrfs,
                "BTRFS_SEND_C_REMOVE_XATTR",
                string_attr(btrfs, "BTRFS_SEND_A_PATH", "file")
                + string_attr(btrfs, "BTRFS_SEND_A_XATTR_NAME", "user.x"),
            ),
            {"command": "remove_xattr", "path": "file", "xattr_name": "user.x"},
            "file",
        ),
        "chmod": (
            make_command(
                btrfs,
                "BTRFS_SEND_C_CHMOD",
                string_attr(btrfs, "BTRFS_SEND_A_PATH", "file")
                + u64_attr(btrfs, "BTRFS_SEND_A_MODE", 0o644),
            ),
            {"command": "chmod", "path": "file", "mode": 0o644},
            "file",
        ),
        "chown": (
            make_command(
                btrfs,
                "BTRFS_SEND_C_CHOWN",
                string_attr(btrfs, "BTRFS_SEND_A_PATH", "file")
                + u64_attr(btrfs, "BTRFS_SEND_A_UID", 1000)
                + u64_attr(btrfs, "BTRFS_SEND_A_GID", 100),
            ),
            {"command": "chown", "path": "file", "user_id": 1000, "group_id": 100},
            "file",
        ),
        "update_extent": (
            make_command(
                btrfs,
                "BTRFS_SEND_C_UPDATE_EXTENT",
                string_attr(btrfs, "BTRFS_SEND_A_PATH", "file")
                + u64_attr(btrfs, "BTRFS_SEND_A_FILE_OFFSET", 10)
                + u64_attr(btrfs, "BTRFS_SEND_A_SIZE", 20),
            ),
            {"command": "update_extent", "path": "file", "file_offset": 10, "size": 20},
            "file",
        ),
        "unspec": (
            make_command(btrfs, "BTRFS_SEND_C_UNSPEC"),
            {"command": "unspec"},
            None,
        ),
    }


def test_decodes_supported_commands(btrfs, tmp_path):
    cases = command_cases(btrfs)

    for name, (command, expected, path) in cases.items():
        stream = write_stream(tmp_path, make_stream(btrfs, command))
        commands, paths = btrfs.BtrfsStream(stream).decode(bogus=False)

        assert commands[0] == expected, name
        assert commands[-1]["command"] == "end"
        if path is not None:
            assert path in paths


def test_decode_reports_stream_lengths(btrfs, tmp_path):
    command = make_command(
        btrfs,
        "BTRFS_SEND_C_MKDIR",
        string_attr(btrfs, "BTRFS_SEND_A_PATH", "dir"),
    )
    data = make_stream(btrfs, command)

    commands, _ = btrfs.BtrfsStream(write_stream(tmp_path, data)).decode()

    end = commands[-1]
    assert end["headers_length"] == 17 + len(command) + 10
    assert end["stream_length"] == len(data)


def test_decode_can_add_bogus_renamed_from(btrfs, tmp_path):
    rename = make_command(
        btrfs,
        "BTRFS_SEND_C_RENAME",
        string_attr(btrfs, "BTRFS_SEND_A_PATH", "old")
        + string_attr(btrfs, "BTRFS_SEND_A_PATH_TO", "new"),
    )

    commands, paths = btrfs.BtrfsStream(
        write_stream(tmp_path, make_stream(btrfs, rename))
    ).decode(bogus=True)

    assert commands[0] == {
        "command": "renamed_from",
        "path": "old",
        "path_to": "new",
    }
    assert commands[1] == {"command": "rename", "path": "old", "path_to": "new"}
    assert list(paths) == ["new", "old"]


def test_decode_omits_bogus_command_by_default(btrfs, tmp_path):
    rename = make_command(
        btrfs,
        "BTRFS_SEND_C_RENAME",
        string_attr(btrfs, "BTRFS_SEND_A_PATH", "old")
        + string_attr(btrfs, "BTRFS_SEND_A_PATH_TO", "new"),
    )

    commands, paths = btrfs.BtrfsStream(
        write_stream(tmp_path, make_stream(btrfs, rename))
    ).decode(bogus=False)

    assert commands[0] == {"command": "rename", "path": "old", "path_to": "new"}
    assert list(paths) == ["old"]


def test_invalid_magic_is_reported_as_unknown_version(btrfs, tmp_path):
    path = write_stream(tmp_path, b"not-a-stream\0" + struct.pack("<I", 1))

    stream = btrfs.BtrfsStream(path)

    assert stream.version is None


def test_short_header_raises_struct_error(btrfs, tmp_path):
    path = write_stream(tmp_path, HEADER[:10])

    with pytest.raises(struct.error):
        btrfs.BtrfsStream(path)


def test_unknown_command_raises_value_error(btrfs, tmp_path):
    data = HEADER + struct.pack("<IHI", 0, 99, 0)
    data += make_command(btrfs, "BTRFS_SEND_C_END")

    with pytest.raises(ValueError, match="Unkown command"):
        btrfs.BtrfsStream(write_stream(tmp_path, data)).decode()


def test_unexpected_attribute_order_raises_value_error(btrfs, tmp_path):
    command = make_command(
        btrfs,
        "BTRFS_SEND_C_MKFILE",
        uuid_attr(btrfs, "BTRFS_SEND_A_UUID", UUID)
        + string_attr(btrfs, "BTRFS_SEND_A_PATH", "file"),
    )

    with pytest.raises(ValueError, match="Unexpected attribute"):
        btrfs.BtrfsStream(write_stream(tmp_path, make_stream(btrfs, command))).decode()


@pytest.mark.parametrize(
    ("command_name", "build_payload"),
    [
        (
            "BTRFS_SEND_C_MKFIFO",
            lambda b: (
                string_attr(b, "BTRFS_SEND_A_PATH", "fifo")
                + uuid_attr(b, "BTRFS_SEND_A_UUID", UUID)
            ),
        ),
        (
            "BTRFS_SEND_C_SUBVOL",
            lambda b: (
                string_attr(b, "BTRFS_SEND_A_PATH", "snap")
                + string_attr(b, "BTRFS_SEND_A_PATH_TO", "not-a-uuid")
            ),
        ),
        (
            "BTRFS_SEND_C_UTIMES",
            lambda b: (
                string_attr(b, "BTRFS_SEND_A_PATH", "file")
                + u64_attr(b, "BTRFS_SEND_A_INO", 1)
            ),
        ),
        (
            "BTRFS_SEND_C_SET_XATTR",
            lambda b: (
                string_attr(b, "BTRFS_SEND_A_PATH", "file")
                + string_attr(b, "BTRFS_SEND_A_XATTR_NAME", "user.x")
                + string_attr(b, "BTRFS_SEND_A_PATH_TO", "not-data")
            ),
        ),
    ],
)
def test_unexpected_attribute_for_each_reader_raises_value_error(
    btrfs, tmp_path, command_name, build_payload
):
    command = make_command(btrfs, command_name, build_payload(btrfs))

    with pytest.raises(ValueError, match="Unexpected attribute"):
        btrfs.BtrfsStream(write_stream(tmp_path, make_stream(btrfs, command))).decode()


def test_constructor_deletes_stream_when_requested(btrfs, tmp_path):
    path = write_stream(tmp_path, make_stream(btrfs))

    btrfs.BtrfsStream(path, delete=True)

    assert not path.exists()


def test_constructor_survives_unlink_failure(btrfs, tmp_path, monkeypatch):
    path = write_stream(tmp_path, make_stream(btrfs))
    monkeypatch.setattr(btrfs, "unlink", lambda name: (_ for _ in ()).throw(OSError))

    btrfs.BtrfsStream(path, delete=True)

    assert path.exists()


def test_constructor_exits_when_stream_cannot_be_read(btrfs, tmp_path):
    with pytest.raises(SystemExit):
        btrfs.BtrfsStream(tmp_path / "missing")


def test_print_by_paths_renders_actions(btrfs, capsys):
    commands = [
        {"command": "mkdir"},
        {"command": "mkfile"},
        {"command": "renamed_from", "path": "tmp"},
        {"command": "set_xattr", "xattr_name": "user.x", "xattr_data": (1, 2)},
        {"command": "update_extent", "file_offset": 10, "size": 20},
        {"command": "truncate", "to_size": 40},
        {"command": "chown", "user_id": 1, "group_id": 2},
        {"command": "chmod", "mode": 0o644},
        {"command": "link", "path_link": "target"},
        {"command": "symlink", "path_link": "target", "inode": 3},
        {"command": "unlink"},
        {"command": "mkfifo"},
        {"command": "rename", "path_to": "new"},
        {"command": "utimes", "atime": 0.0, "mtime": 0.0, "ctime": 0.0},
        {
            "command": "snapshot",
            "uuid": "u",
            "ctransid": 5,
            "clone_uuid": "c",
            "clone_ctransid": 6,
        },
        {"command": "custom"},
    ]
    paths = OrderedDict([("file", list(range(len(commands))))])

    btrfs.print_by_paths(paths, commands, filter=False, csv=False)

    output = capsys.readouterr().out
    for expected in [
        "\nfile\n",
        "\tmkdir",
        "\tmkfile",
        'renamed from "tmp"',
        "xattr user.x (1, 2)",
        "update extents 10 -> 30",
        "truncate 40",
        "owner 1:2",
        "mode 644",
        'link to "target"',
        'symlink to "target" (inode 3)',
        "\tunlink",
        "\tmkfifo",
        'rename to "new',
        "times a=",
        "snapshot: uuid=u, ctransid=5, clone_uuid=c, clone_ctransid=6",
        "15, ",
    ]:
        assert expected in output


def test_print_by_paths_escapes_csv_separators(btrfs, capsys):
    commands = [
        {"command": "mkdir"},
        {"command": "rename", "path_to": "a;b"},
    ]
    paths = OrderedDict([("dir;1", [0, 1])])

    btrfs.print_by_paths(paths, commands, filter=False, csv=True)

    output = capsys.readouterr().out
    assert "dir\\;1;" in output
    assert "a\\;b" in output


def test_print_by_paths_filters_temporary_paths(btrfs, capsys):
    commands = [
        {"command": "mkfile"},
        {"command": "rename", "path_to": "new"},
        {"command": "renamed_from", "path": "old"},
        {"command": "rmdir"},
    ]
    paths = OrderedDict(
        [
            ("o123-1-0", [0, 1]),
            ("o456-1-0", [2, 3]),
        ]
    )

    btrfs.print_by_paths(paths, commands, filter=True, csv=False)

    assert capsys.readouterr().out == ""


def test_time_str_for_known_epochs(btrfs):
    previous = os.environ.get("TZ")
    os.environ["TZ"] = "UTC"
    time.tzset()
    try:
        assert btrfs.time_str(0) == "1970/01/01 00:00:00"
        assert btrfs.time_str(1610391575.9802792) == "2021/01/11 18:59:35"
    finally:
        if previous is None:
            del os.environ["TZ"]
        else:
            os.environ["TZ"] = previous
        time.tzset()
