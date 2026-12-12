#!/usr/bin/env python3
"""Open a URL with userContent.css installed as Firefox userContent.css.

This creates a temporary Firefox profile, copies the stylesheet to
<profile>/chrome/userContent.css, enables legacy profile customizations, and
drives Firefox with Selenium.

Examples:
    ./userstyle-browser.py https://example.com
    ./userstyle-browser.py --screenshot /tmp/opencode/page.png URL
    ./userstyle-browser.py --wait-for '.selector' --wait 2 --eval 'return getComputedStyle(document.querySelector(".selector")).backgroundColor' URL
    ./userstyle-browser.py --headful URL
    ./userstyle-browser.py --profile default-release URL
"""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from selenium import webdriver
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.firefox.firefox_profile import FirefoxProfile
from selenium.webdriver.firefox.options import Options
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

HERE = Path(__file__).resolve().parent


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("url", help="Page to open")
    parser.add_argument(
        "--userstyle",
        type=Path,
        default=HERE / "userContent.css",
        help="Stylesheet to install (default: userContent.css next to this script)",
    )
    parser.add_argument(
        "--headful",
        action="store_true",
        help="Show the browser window instead of running headless",
    )
    parser.add_argument(
        "--window-size",
        default="1366x768",
        metavar="WxH",
        help="Viewport size, for example 1366x768",
    )
    parser.add_argument(
        "--wait-for",
        metavar="CSS",
        help="Wait until this CSS selector exists before evaluating or screenshotting",
    )
    parser.add_argument(
        "--wait",
        type=float,
        default=0.0,
        metavar="SECONDS",
        help="Sleep after the page settles",
    )
    parser.add_argument(
        "--wait-timeout",
        type=float,
        default=60.0,
        help="Page load and selector timeout in seconds",
    )
    parser.add_argument(
        "--eval",
        dest="script",
        metavar="JS",
        help="JavaScript function body to evaluate after loading; use `return` to emit a value",
    )
    parser.add_argument(
        "--screenshot",
        type=Path,
        metavar="PATH",
        help="Save a screenshot to this path",
    )
    parser.add_argument(
        "--keep-profile",
        action="store_true",
        help="Keep the temporary Firefox profile and report its path",
    )
    parser.add_argument(
        "--profile",
        metavar="NAME_OR_DIR",
        help="Copy cookies, logins, and permissions from this Firefox profile "
        "(name under the Firefox profile directory, or an absolute path)",
    )
    parser.add_argument(
        "--hover",
        metavar="CSS",
        help="Move the pointer over the first element matching this selector before evaluating or screenshotting",
    )
    return parser.parse_args()


FIREFOX_PROFILE_DIRS = (
    Path.home() / ".config/mozilla/firefox",
    Path.home() / ".mozilla/firefox",
)


def resolve_profile(name: str) -> Path:
    path = Path(name).expanduser()
    if path.is_dir():
        return path
    for base in FIREFOX_PROFILE_DIRS:
        candidate = base / name
        if candidate.is_dir():
            return candidate
    raise FileNotFoundError(f"Firefox profile not found: {name}")


def copy_logged_in_state(source: Path, profile: Path) -> None:
    """Copy the auth state that makes logged-in pages render.

    The cookie database is checkpointed into a temporary copy first so the
    result is a single consistent file even while the source profile is open.
    """
    cookie_db = source / "cookies.sqlite"
    if cookie_db.is_file():
        with tempfile.TemporaryDirectory(prefix="ff_cookies_") as tmp:
            snapshot = Path(tmp) / "cookies.sqlite"
            shutil.copy2(cookie_db, snapshot)
            wal = source / "cookies.sqlite-wal"
            if wal.is_file():
                shutil.copy2(wal, snapshot.with_name(snapshot.name + "-wal"))
            connection = sqlite3.connect(snapshot)
            try:
                connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            finally:
                connection.close()
            shutil.copy2(snapshot, profile / "cookies.sqlite")

    for name in ("cert9.db", "key4.db", "logins.json", "permissions.sqlite"):
        candidate = source / name
        if candidate.is_file():
            shutil.copy2(candidate, profile / name)


def make_profile(userstyle: Path, auth_profile: Path | None = None) -> tuple[Path, Path]:
    root = Path(tempfile.mkdtemp(prefix="ff_userstyle_"))
    profile = root / "profile"
    chrome = profile / "chrome"
    chrome.mkdir(parents=True)
    shutil.copy(userstyle, chrome / "userContent.css")
    (profile / "user.js").write_text(
        'user_pref("toolkit.legacyUserProfileCustomizations.stylesheets", true);\n'
        'user_pref("media.volume_scale", "0.0");\n'
    )
    if auth_profile is not None:
        copy_logged_in_state(auth_profile, profile)
    return root, profile


def main() -> int:
    args = parse_args()
    try:
        width, height = (int(part) for part in args.window_size.lower().split("x", 1))
    except ValueError:
        print("error: --window-size must look like 1366x768", file=sys.stderr)
        return 2

    if not args.userstyle.is_file():
        print(f"error: stylesheet not found: {args.userstyle}", file=sys.stderr)
        return 2

    auth_profile = None
    if args.profile:
        try:
            auth_profile = resolve_profile(args.profile)
        except FileNotFoundError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2

    profile_root, profile = make_profile(args.userstyle, auth_profile)
    options = Options()
    options.profile = FirefoxProfile(str(profile))
    if not args.headful:
        options.add_argument("-headless")

    record: dict[str, Any] = {"url": args.url, "ok": False}
    driver = None
    try:
        driver = webdriver.Firefox(options=options)
        driver.set_page_load_timeout(args.wait_timeout)
        driver.set_window_size(width, height)
        driver.get(args.url)

        if args.wait_for:
            WebDriverWait(driver, args.wait_timeout).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, args.wait_for))
            )
        if args.wait:
            time.sleep(args.wait)
        if args.hover:
            element = driver.find_element(By.CSS_SELECTOR, args.hover)
            ActionChains(driver).move_to_element(element).perform()
            time.sleep(0.5)

        record["final_url"] = driver.current_url
        record["title"] = driver.title
        if args.script:
            record["result"] = driver.execute_script(args.script)
        if args.screenshot:
            args.screenshot.parent.mkdir(parents=True, exist_ok=True)
            driver.save_screenshot(str(args.screenshot))
            record["screenshot"] = str(args.screenshot)
        record["ok"] = True
    except Exception as excinfo:  # noqa: BLE001 - report failures as JSON
        record["error"] = repr(excinfo)
        return_code = 1
    else:
        return_code = 0
    finally:
        if driver is not None:
            driver.quit()
        if not args.keep_profile:
            shutil.rmtree(profile_root, ignore_errors=True)
        else:
            record["profile"] = str(profile_root)
            print(f"profile: {profile_root}", file=sys.stderr)

    print(json.dumps(record, ensure_ascii=False, indent=2, default=str))
    return return_code


if __name__ == "__main__":
    raise SystemExit(main())
