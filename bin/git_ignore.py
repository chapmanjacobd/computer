"""Shared path and gitignore-file helpers for the git-ignore commands."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path


class IgnoreError(Exception):
    """An invalid ignore request or failed Git operation."""


def git_out(args: list[str], cwd: str) -> str:
    """Return stripped stdout from a successful git command."""
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        text=True,
        encoding="utf-8",
        errors="surrogateescape",
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or f"git {' '.join(args)} failed"
        raise IgnoreError(detail)
    return result.stdout.rstrip("\n")


def escape_literal(path: str) -> str:
    """Return a gitignore pattern matching only *path*."""
    trailing_spaces = len(path) - len(path.rstrip(" "))
    escaped = []
    for index, char in enumerate(path):
        if char == "\\" or char in "*?[]" or (index == 0 and char in "#!"):
            escaped.append("\\" + char)
        elif char == " " and index >= trailing_spaces:
            escaped.append("\\ ")
        else:
            escaped.append(char)
    return "".join(escaped)


def normalize(root: Path, cwd: str, argument: str) -> str:
    """Convert an argument to a repository-relative path or pattern."""
    if not argument:
        raise IgnoreError("empty path")
    if "\n" in argument or "\r" in argument:
        raise IgnoreError("paths containing newlines cannot be added to ignore")
    root_text = os.path.normpath(str(root))
    if os.path.isabs(argument):
        if argument == root_text or argument.startswith(root_text + os.sep):
            candidate = argument
        elif not os.path.exists(argument):
            # Keep the convenience where /path means repo-root-relative.
            candidate = os.path.join(root_text, argument.lstrip("/"))
        else:
            raise IgnoreError(f"path is outside the repository: {argument}")
    else:
        candidate = os.path.join(cwd, argument)
    absolute = os.path.normpath(candidate)
    try:
        common = os.path.commonpath((root_text, absolute))
    except ValueError as exc:
        raise IgnoreError(f"path is outside the repository: {argument}") from exc
    if common != root_text:
        raise IgnoreError(f"path is outside the repository: {argument}")
    relative = os.path.relpath(absolute, root_text)
    if relative in (".", ""):
        raise IgnoreError(f"not a path inside the repository: {argument}")
    relative = relative.replace(os.sep, "/")
    if argument.endswith("/") and not relative.endswith("/"):
        relative += "/"
    return relative


def append_patterns(target: Path, patterns: list[str]) -> None:
    """Append patterns that are not already present, preserving the rest."""
    existing_text = ""
    existing: set[str] = set()
    if target.exists():
        with open(
            target,
            "r",
            encoding="utf-8",
            errors="surrogateescape",
            newline="",
        ) as handle:
            existing_text = handle.read()
        existing = set(existing_text.splitlines())
    additions = []
    for pattern in patterns:
        if pattern in existing:
            continue
        existing.add(pattern)
        additions.append(pattern)
    if not additions:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(
        target,
        "a",
        encoding="utf-8",
        errors="surrogateescape",
        newline="",
    ) as handle:
        if existing_text and not existing_text.endswith(("\n", "\r")):
            handle.write("\n")
        for pattern in additions:
            handle.write(pattern + "\n")
