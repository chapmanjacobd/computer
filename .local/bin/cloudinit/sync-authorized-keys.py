#!/usr/bin/env python3
"""Copy the active keys from authorized_keys into cloud-init user-data.

Every ``ssh_authorized_keys:`` list in the cloud-init user-data file is
replaced with the active (non-comment) lines from ``~/.ssh/authorized_keys``,
so cloud-init images trust the same keys as this machine.

Run it after adding or removing keys:

    sync-authorized-keys.py --verbose
"""

from __future__ import annotations

import argparse
import difflib
import logging
import os
import re
import sys
import tempfile
from pathlib import Path

DEFAULT_AUTHORIZED_KEYS = Path.home() / ".ssh" / "authorized_keys"
DEFAULT_USER_DATA = Path(__file__).resolve().with_name("user-data")

BLOCK_RE = re.compile(r"^(?P<indent>[ \t]*)ssh_authorized_keys:[ \t]*(?:#.*)?$")

log = logging.getLogger("sync-authorized-keys")


def read_keys(path: Path) -> list[str]:
    keys: list[str] = []
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            log.debug("%s:%d: skipped", path, lineno)
            continue
        keys.append(line)
    return keys


def _leading_whitespace(line: str) -> str:
    return line[: len(line) - len(line.lstrip(" \t"))]


def replace_blocks(text: str, keys: list[str]) -> tuple[str, int]:
    """Replace each ssh_authorized_keys list, keeping the block's indentation."""
    lines = text.split("\n")
    out: list[str] = []
    blocks = 0
    i = 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        match = BLOCK_RE.match(line)
        if not match:
            continue

        indent = match.group("indent")
        while i < len(lines):
            body = lines[i]
            deeper = len(_leading_whitespace(body)) > len(indent)
            if not deeper or not body.strip():
                break
            i += 1

        for key in keys:
            out.append(f"{indent}  - {key}")
        blocks += 1

    return "\n".join(out), blocks


def write_atomic(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    tmp_path = Path(tmp)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(tmp_path, path.stat().st_mode & 0o7777)
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--authorized-keys",
        type=Path,
        default=DEFAULT_AUTHORIZED_KEYS,
        help="source file (default: %(default)s)",
    )
    parser.add_argument(
        "--user-data",
        type=Path,
        default=DEFAULT_USER_DATA,
        help="cloud-init file to update (default: %(default)s)",
    )
    parser.add_argument("-n", "--dry-run", action="store_true", help="print the diff, write nothing")
    parser.add_argument("-v", "--verbose", action="count", default=0, help="log more detail (repeatable)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(message)s",
    )

    try:
        keys = read_keys(args.authorized_keys)
    except OSError as error:
        log.error("cannot read %s: %s", args.authorized_keys, error)
        return 1
    if not keys:
        log.error("no active keys in %s; refusing to empty the cloud-init keys", args.authorized_keys)
        return 1
    log.info("found %d active key(s) in %s", len(keys), args.authorized_keys)

    try:
        old_text = args.user_data.read_text(encoding="utf-8")
    except OSError as error:
        log.error("cannot read %s: %s", args.user_data, error)
        return 1

    new_text, blocks = replace_blocks(old_text, keys)
    if blocks == 0:
        log.error("no ssh_authorized_keys block in %s", args.user_data)
        return 1

    if new_text == old_text:
        log.info("%s already up to date", args.user_data)
        return 0

    diff = difflib.unified_diff(
        old_text.splitlines(True),
        new_text.splitlines(True),
        fromfile=str(args.user_data),
        tofile=str(args.user_data),
    )
    if args.dry_run or args.verbose:
        sys.stdout.writelines(diff)
        if args.dry_run:
            log.info("dry run: %s not written", args.user_data)
            return 0

    write_atomic(args.user_data, new_text)
    log.info("wrote %d key(s) into %d block(s) of %s", len(keys), blocks, args.user_data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
