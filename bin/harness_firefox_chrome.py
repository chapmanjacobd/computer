#!/usr/bin/env python3
"""Reproduce the Firefox Suggest omnibox favicon bug in browser chrome.

Creates a temp profile with userChrome.css + userContent.css, launches Firefox
headful under Xvfb, builds some history, opens the urlbar view, and dumps the
favicon elements plus a screenshot of the whole X root window.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from selenium import webdriver
from selenium.webdriver.firefox.firefox_profile import FirefoxProfile
from selenium.webdriver.firefox.options import Options
from selenium.webdriver.firefox.service import Service

HERE = Path("/home/xk/.github/firefox")


def make_profile(
    with_userchrome: bool,
    with_usercontent: bool,
    userstyle: Path | None = None,
    userchrome: Path | None = None,
) -> tuple[Path, Path]:
    root = Path(tempfile.mkdtemp(prefix="ff_urlbar_"))
    profile = root / "profile"
    chrome = profile / "chrome"
    chrome.mkdir(parents=True)
    if with_userchrome:
        shutil.copy(userchrome or HERE / "userChrome.css", chrome / "userChrome.css")
    if with_usercontent:
        shutil.copy(userstyle or HERE / "userContent.css", chrome / "userContent.css")
    (profile / "user.js").write_text(
        "\n".join(
            [
                'user_pref("toolkit.legacyUserProfileCustomizations.stylesheets", true);',
                'user_pref("browser.shell.checkDefaultBrowser", false);',
                'user_pref("browser.startup.page", 0);',
                'user_pref("browser.startup.homepage", "about:blank");',
                'user_pref("browser.aboutwelcome.enabled", false);',
                'user_pref("browser.urlbar.suggest.history", true);',
                'user_pref("browser.urlbar.suggest.bookmark", true);',
                'user_pref("browser.urlbar.suggest.searches", true);',
                'user_pref("browser.urlbar.suggest.openpage", true);',
                'user_pref("browser.urlbar.maxRichResults", 12);',
                'user_pref("browser.newtabpage.enabled", false);',
                'user_pref("datareporting.policy.dataSubmissionEnabled", false);',
                'user_pref("toolkit.telemetry.enabled", false);',
                'user_pref("media.volume_scale", "0.0");',
                "",
            ]
        )
    )
    return root, profile


QUERY_JS = r"""
const view = document.querySelector(".urlbarView");
const rows = [...document.querySelectorAll(".urlbarView-row")];
const out = rows.map((row) => {
  const img = row.querySelector(".urlbarView-favicon");
  const cs = img ? getComputedStyle(img) : null;
  const rect = img ? img.getBoundingClientRect() : null;
  return {
    type: row.getAttribute("type"),
    rowBackground: getComputedStyle(row).backgroundColor,
    innerBackground: getComputedStyle(
      row.querySelector(".urlbarView-row-inner")
    ).backgroundColor,
    dynamicType: row.getAttribute("dynamicType"),
    source: row.getAttribute("source"),
    selected: row.hasAttribute("selected"),
    faviconHTML: img ? img.outerHTML : null,
    ancestors: img
      ? (() => {
          const out = [];
          let node = img;
          while (node && node !== document.documentElement) {
            out.push(
              `${node.nodeName.toLowerCase()}` +
                (node.id ? `#${node.id}` : "") +
                (node.className && typeof node.className === "string"
                  ? `.${node.className.trim().replace(/\\s+/g, ".")}`
                  : "") +
                (node.getAttribute && node.getAttribute("role")
                  ? `[role=${node.getAttribute("role")}]`
                  : "")
            );
            node = node.parentElement;
          }
          return out;
        })()
      : null,
    src: img ? img.currentSrc || img.src : null,
    natural: img ? [img.naturalWidth, img.naturalHeight] : null,
    complete: img ? img.complete : null,
    backgroundColor: cs ? cs.backgroundColor : null,
    cssVarSelected: cs
      ? cs.getPropertyValue("--urlbarview-background-color-selected")
      : null,
    cssVarPanel: cs ? cs.getPropertyValue("--urlbar-background-color-focus") : null,
    display: cs ? cs.display : null,
    visibility: cs ? cs.visibility : null,
    opacity: cs ? cs.opacity : null,
    color: cs ? cs.color : null,
    fill: cs ? cs.fill : null,
    fillOpacity: cs ? cs.fillOpacity : null,
    backgroundImage: cs ? cs.backgroundImage : null,
    maskImage: cs ? cs.maskImage : null,
    content: cs ? cs.content : null,
    rect: rect ? {x: rect.x, y: rect.y, w: rect.width, h: rect.height} : null,
  };
});
const viewCS = view ? getComputedStyle(view) : null;
const bgEl = document.querySelector(".urlbarView-background");
const bgCS = bgEl ? getComputedStyle(bgEl) : null;
return {
  viewOpen: view ? view.matches(":popover-open") : null,
  viewBackground: viewCS ? viewCS.backgroundColor : null,
  viewColor: viewCS ? viewCS.color : null,
  panelBackground: bgCS ? bgCS.backgroundColor : null,
  panelBackgroundImage: bgCS ? bgCS.backgroundImage : null,
  rows: out,
};
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--query", default="exam")
    ap.add_argument("--no-userchrome", action="store_true")
    ap.add_argument("--no-usercontent", action="store_true")
    ap.add_argument("--userstyle", type=Path)
    ap.add_argument("--userchrome-style", type=Path)
    ap.add_argument("--keep-profile", action="store_true")
    ap.add_argument("--screenshot", type=Path, default=Path("/tmp/opencode/urlbar.png"))
    ap.add_argument("--width", default="1366x900")
    ap.add_argument(
        "--chrome-css",
        action="append",
        default=[],
        help="CSS injected into browser chrome before opening the view",
    )
    args = ap.parse_args()

    width, height = (int(v) for v in args.width.split("x"))

    display = ":57"
    xvfb = subprocess.Popen(
        ["Xvfb", display, "-screen", "0", f"{width}x{height}x24"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    os.environ["DISPLAY"] = display
    os.environ.pop("WAYLAND_DISPLAY", None)
    os.environ["GDK_BACKEND"] = "x11"
    os.environ["MOZ_ENABLE_WAYLAND"] = "0"
    os.environ["XDG_SESSION_TYPE"] = "x11"
    os.environ["MOZ_REMOTE_ALLOW_SYSTEM_ACCESS"] = "1"
    time.sleep(1)

    root, profile = make_profile(
        not args.no_userchrome,
        not args.no_usercontent,
        args.userstyle,
        args.userchrome_style,
    )
    options = Options()
    options.profile = FirefoxProfile(str(profile))

    driver = None
    record = {"ok": False, "profile": str(root)}
    try:
        driver = webdriver.Firefox(
            options=options, service=Service(log_output=str(Path(root) / "gecko.log"))
        )
        driver.set_page_load_timeout(60)
        driver.set_window_size(width, height - 100)

        for url in ("https://example.com/", "https://www.wikipedia.org/"):
            try:
                driver.get(url)
                time.sleep(2)
            except Exception as exc:  # noqa: BLE001
                record.setdefault("visit_errors", []).append([url, repr(exc)])

        driver.set_context("chrome")
        if args.chrome_css:
            driver.execute_script(
                """
                const style = document.createElement("style");
                style.textContent = arguments[0];
                document.documentElement.appendChild(style);
                """,
                "\n".join(args.chrome_css),
            )
        opened = driver.execute_script(
            """
            const bar = document.getElementById("urlbar");
            bar.focus();
            const input = document.getElementById("urlbar-input");
            input.value = arguments[0];
            input.dispatchEvent(new InputEvent("input", {bubbles: true, data: arguments[0]}));
            return {focused: document.activeElement.id, value: input.value};
            """,
            args.query,
        )
        record["opened"] = opened
        time.sleep(3)
        record["inspect"] = driver.execute_script(QUERY_JS)

        args.screenshot.parent.mkdir(parents=True, exist_ok=True)
        time.sleep(2)
        from Xlib import X, display as xdisplay

        dpy = xdisplay.Display()
        rootw = dpy.screen().root
        windows = []

        def walk(win, depth=0):
            try:
                name = win.get_wm_name()
                geom = win.get_geometry()
                attrs = win.get_attributes()
                windows.append(
                    {
                        "id": hex(win.id),
                        "name": name,
                        "depth": depth,
                        "mapped": attrs.map_state == X.IsViewable,
                        "size": [geom.width, geom.height],
                    }
                )
                for child in win.query_tree().children:
                    walk(child, depth + 1)
            except Exception:  # noqa: BLE001
                pass

        walk(rootw)
        record["windows"] = windows
        candidates = [
            w
            for w in windows
            if w["mapped"] and w["id"] != hex(rootw.id) and w["size"][0] > 100
        ]
        window_id = (
            max(candidates, key=lambda w: w["size"][0] * w["size"][1])["id"]
            if candidates
            else None
        )
        record["window_id"] = window_id
        subprocess.run(
            ["import", "-window", window_id or "root", str(args.screenshot)],
            check=False,
            timeout=30,
        )
        record["screenshot"] = str(args.screenshot)
        record["ok"] = True
    except Exception as exc:  # noqa: BLE001
        record["error"] = repr(exc)
    finally:
        if driver is not None:
            driver.quit()
        xvfb.terminate()
        xvfb.wait(timeout=10)
        log = root / "gecko.log"
        if not record.get("ok") and log.is_file():
            record["gecko_log_tail"] = log.read_text(errors="replace")[-3000:]
        if not args.keep_profile:
            shutil.rmtree(root, ignore_errors=True)

    print(json.dumps(record, indent=2, ensure_ascii=False, default=str))
    return 0 if record.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
