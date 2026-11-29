#!/usr/bin/env pytest

import importlib.util
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar
from urllib.parse import quote

import pytest
from bs4 import BeautifulSoup

MODULE_PATH = Path(__file__).with_name("directdownload.best.py")

spec = importlib.util.spec_from_file_location("directdownload_best", MODULE_PATH)
directdownload_best = importlib.util.module_from_spec(spec)
spec.loader.exec_module(directdownload_best)


def dl_url(filename, host="cloud"):
    return f"https://{host}.example.com/download.php?file={quote(filename)}&id=1&key=abc"


def row(tags, filename, size, host="cloud"):
    tags_html = "".join(f'<span class="dl-tag">{tag}</span>' for tag in tags)
    return f"""
    <div class="tr dl-main">
        <div class="td">
            <span class="dl-tags">{tags_html}</span>
            <a href="{dl_url(filename, host)}">{filename}</a>
        </div>
        <div class="td">{size}</div>
    </div>
    """


def site_row(label, url, size="1 MB"):
    return f"""
    <div class="tr">
        <div class="td"><a href="{url}">{label}</a></div>
        <div class="td">{size}</div>
    </div>
    """


def download_page(*rows, title="Sample Game English"):
    return BeautifulSoup(
        f"""
        <html><head><title>{title} - Example</title></head><body>
            <section class="download-section" id="download">
                <h1 class="entry-title">{title}</h1>
                <div id="acf-content-wrapper">
                    <div class="download-links table">{"".join(rows)}</div>
                </div>
            </section>
        </body></html>
        """,
        "html.parser",
    )


def parse(*rows, title="Sample Game English"):
    return directdownload_best.parse_download_page(download_page(*rows, title=title))


def selected(*rows, title="Sample Game English"):
    return directdownload_best.select_downloads(parse(*rows, title=title))


def test_english_gdi_beats_english_cdi():
    page = parse(
        row(["English v1.0"], "Game (English v1.0)[CDI].7z", "500 MB", "raziel"),
        row(["English v1.0"], "Game (English v1.0)[GDI].7z", "600 MB", "alucard"),
        row(["Japan"], "[GDI] Game (JP).7z", "550 MB", "sydney"),
        row(["Japan"], "[CDI] Game (JP).7z", "450 MB", "ashley"),
    )

    assert [link.format for link in page.links] == ["cdi", "gdi", "gdi", "cdi"]
    assert [link.language for link in page.links] == [
        "english",
        "english",
        "japanese",
        "japanese",
    ]

    chosen = directdownload_best.select_downloads(page)
    assert [link.label for link in chosen] == ["Game (English v1.0)[GDI].7z"]


def test_all_discs_of_selected_release_are_downloaded():
    chosen = selected(
        row(
            ["English v0.1", "Disc 1"],
            "Game (English v0.1) (Disc 1).7z",
            "262 MB",
            "cloud",
        ),
        row(
            ["English v0.1", "Disc 2"],
            "Game (English v0.1) (Disc 2).7z",
            "202 MB",
            "meryl",
        ),
    )

    assert [link.part for link in chosen] == ["disc 1", "disc 2"]


def test_newest_english_version_wins_without_dates():
    chosen = selected(
        row(["English v1.0.3.8"], "Game (English v1.0.3.8).zip", "3 MB", "ryu"),
        row(["English v1.0.10"], "Game (English v1.0.10).zip", "3 MB", "iori"),
        row(["Japan"], "Game (Japan).zip", "2.5 MB", "snake"),
    )

    assert [link.label for link in chosen] == ["Game (English v1.0.10).zip"]


def test_first_release_wins_when_versions_tie():
    chosen = selected(
        row(["English v1.0.3.8"], "Game (English v1.0.3.8).zip", "3 MB", "ryu"),
        row(
            ["English v1.0.3.8"], "Game (English v1.0.3.8)[No QoL].zip", "3 MB", "iori"
        ),
    )

    assert [link.label for link in chosen] == ["Game (English v1.0.3.8).zip"]


def test_supplementary_files_are_included_but_not_cdi():
    chosen = selected(
        row(["English v1.0"], "Game (English v1.0)[GDI].7z", "600 MB", "alucard"),
        row(["English v1.0"], "Game (English v1.0)[CDI].7z", "500 MB", "raziel"),
        row(["English v1.0"], "Game Manual.pdf", "5 MB", "docs"),
        row(["English v1.0"], "Bonus Data", "100 MB", "extra"),
        row(["French v1.0"], "Game (French v1.0).7z", "590 MB", "meryl"),
    )

    assert [link.label for link in chosen] == [
        "Game (English v1.0)[GDI].7z",
        "Game Manual.pdf",
        "Bonus Data",
    ]


def test_download_directory_uses_domain_and_page():
    args = SimpleNamespace(prefix="/downloads")

    assert directdownload_best.download_directory(
        args, "https://example.com/repo/dc-iso/sample-game-japan/"
    ) == Path("/downloads/example.com/sample-game-japan")

    assert directdownload_best.download_directory(
        args, "https://host.example/files/game.7z"
    ) == Path("/downloads/host.example/files")

    assert directdownload_best.download_directory(
        args, "/tmp/opencode/page_snes.html"
    ) == Path("/downloads/local/page_snes")


def test_output_name_uses_query_filename():
    page = parse(
        row(
            ["English v1.0"],
            "Sample Game (English v1.3)[GDI].7z",
            "618 MB",
            "alucard",
        )
    )
    link = page.links[0]

    assert (
        directdownload_best.output_name_for_link(link, page.title)
        == "Sample Game English v1.3[GDI].7z"
    )


def test_page_title_prefers_entry_title_over_downloads_heading():
    page = parse(title="Sample Game A English MTL")
    assert page.title == "Sample Game A English MTL"


def test_title_matching_uses_whole_tokens():
    link = directdownload_best.DownloadLink(
        url="https://example.com/repo/psp/sample-portable-game/",
        label="Sample Portable Game",
        context="",
        order=0,
    )

    assert not directdownload_best.link_matches_words(link, {"port"})
    assert directdownload_best.link_matches_words(link, {"sample", "portable"})


def test_page_link_at_max_depth_is_not_saved_as_a_file(monkeypatch):
    page_url = "https://example.com/repo/psp/sample-game-b-jpn/"
    dlc_url = (
        "https://example.com/repo/sony-psp-dlc-list-psp-downloadable-content/"
    )
    page = download_page(
        row(["English v1.0"], "Sample Game B (English v1.0).7z", "446 MB", "maria"),
        site_row("DLC available here", dlc_url, "0 MB"),
        title="Sample Game B English MTL",
    )

    downloads = []
    monkeypatch.setattr(directdownload_best, "fetch_html", lambda args, url: str(page))
    monkeypatch.setattr(
        directdownload_best,
        "download_file",
        lambda args, url, output_name=None, page_url=None: (
            downloads.append((url, output_name)) or f"/tmp/{output_name}"
        ),
    )

    args = SimpleNamespace(
        local_html=False, select_only=False, prefix="/tmp", sleep_links=0, max_depth=0
    )
    state = directdownload_best.RunState()
    handled = directdownload_best.process_url(args, page_url, state)

    assert handled is True
    assert [url for url, _name in downloads] == [
        "https://maria.example.com/download.php?file=Sample%20Game%20B%20%28English%20v1.0%29.7z&id=1&key=abc"
    ]


def test_dlc_index_is_detected_and_filtered_by_parent_title():
    rows = [
        site_row(f"Other {index}", f"https://example.com/repo/psp/item-{index}/")
        for index in range(25)
    ]
    page = parse(*rows, title="Sony PSP DLC List")

    assert directdownload_best.is_listing_page(page)
    words = directdownload_best.significant_words("Sample Game C English MTL")
    assert words == {"sample", "game"}
    assert [
        link.label
        for link in page.links
        if directdownload_best.link_matches_words(link, words)
    ] == []


def test_nested_dlc_index_does_not_download_every_game(monkeypatch):
    parent_url = "https://example.com/repo/psp/sample-game-c-jpn/"
    dlc_url = (
        "https://example.com/repo/sony-psp-dlc-list-psp-downloadable-content/"
    )
    parent = download_page(
        row(
            ["English (MTL) v1.0"],
            "Sample Game C (English v1.0).7z",
            "916 MB",
            "cloud",
        ),
        site_row("DLC available here", dlc_url, "0 MB"),
        title="Sample Game C English MTL",
    )
    dlc_rows = [
        site_row(
            f"Other {index}", f"https://example.com/repo/psp/other-{index}/"
        )
        for index in range(25)
    ]
    dlc_rows.append(site_row("Sample Game C", parent_url))
    dlc = download_page(*dlc_rows, title="Sony PSP DLC List")

    pages = {parent_url: str(parent), dlc_url: str(dlc)}
    downloads = []
    monkeypatch.setattr(directdownload_best, "fetch_html", lambda args, url: pages[url])
    monkeypatch.setattr(
        directdownload_best,
        "download_file",
        lambda args, url, output_name=None, page_url=None: (
            downloads.append((url, output_name, page_url)) or f"/tmp/{output_name}"
        ),
    )

    args = SimpleNamespace(
        local_html=False, select_only=False, prefix="/tmp", sleep_links=0, max_depth=2
    )
    state = directdownload_best.RunState()
    handled = directdownload_best.process_url(args, parent_url, state)

    assert handled is True
    assert [name for _url, name, _page in downloads] == [
        "Sample Game C English v1.0.7z"
    ]
    assert {page for _url, _name, page in downloads} == {parent_url}
    assert state.visited_urls == {parent_url, dlc_url}
    assert state.files_downloaded == 1


def test_is_file_url_recognizes_download_php():
    assert directdownload_best.is_file_url(
        "https://cloud.example.com/download.php?file=x.7z"
    )
    assert not directdownload_best.is_file_url(
        "https://example.com/repo/psp/game/"
    )
    assert not directdownload_best.is_file_url("https://example.com/index.html")


def test_pace_links_sleeps_between_calls(monkeypatch):
    sleeps = []
    clock = [100.0]
    monkeypatch.setattr(directdownload_best.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        directdownload_best.time, "sleep", lambda seconds: sleeps.append(seconds)
    )
    args = SimpleNamespace(sleep_links=3)

    directdownload_best.pace_links(args)
    directdownload_best.mark_link_finished(args)
    clock[0] = 101.0
    directdownload_best.pace_links(args)
    directdownload_best.mark_link_finished(args)

    assert sleeps == [2.0]


def test_html_looks_blocked():
    assert directdownload_best.html_looks_blocked(
        "<html><title>429 Too Many Requests</title></html>"
    )
    assert directdownload_best.html_looks_blocked(
        "<html><title>Access Denied</title></html>"
    )
    assert not directdownload_best.html_looks_blocked(
        "<html><title>Sample Game</title></html>"
    )


def make_args(**overrides):
    defaults = {
        "local_html": False,
        "select_only": False,
        "prefix": "/tmp",
        "sleep_links": 0,
        "max_depth": 2,
        "selenium": False,
        "driver": None,
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def test_link_properties_and_release_key() -> None:
    link = directdownload_best.DownloadLink(
        url="https://host.example/repo/psp/game-bad/",
        label="Game (Disc 2) (English v1.0)",
        context="English v1.0",
        order=0,
        format="",
        language="english",
        part="disc 2",
    )
    assert link.is_english
    assert not link.is_cdi
    assert link.is_game
    assert link.release_key[0] == "english"


def test_release_key_falls_back_to_url_path() -> None:
    link = directdownload_best.DownloadLink("https://host/x.7z", "", "", 0)
    assert link.release_key == ("", "", "/x.7z")


@pytest.mark.parametrize(
    ("text", "url", "expected"),
    [
        ("", "https://host/game.GDI", "gdi"),
        ("", "https://host/game.cdi", "cdi"),
        ("", "https://host/game.chd", "chd"),
        ("bin/cue", "", "bin"),
        ("", "https://host/game.bin", "bin"),
        ("", "https://host/game.cue", "bin"),
        ("a rom file", "", "rom"),
        ("", "https://host/game.zip", "zip"),
        ("", "https://host/game.7z", "7z"),
        ("", "https://host/game.rar", "rar"),
        ("", "https://host/repo/psx-iso/game/", ""),
        ("plain label", "", ""),
    ],
)
def test_detect_format(text: str, url: str, expected: str) -> None:
    assert directdownload_best.detect_format(text, url) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("English v1.0", "english"),
        ("Eng patch", "english"),
        ("Japan", "japanese"),
        ("NTSC-J", "japanese"),
        ("Europe", "europe"),
        ("PAL", "europe"),
        ("USA", "usa"),
        ("NTSC-U", "usa"),
        ("unknown", ""),
    ],
)
def test_detect_language(text: str, expected: str) -> None:
    assert directdownload_best.detect_language(text) == expected


def test_detect_part_and_supplementary_helpers() -> None:
    assert directdownload_best.detect_part("Game (Disc 1)") == "disc 1"
    assert directdownload_best.detect_part("Game (Volume 3)") == "volume 3"
    assert directdownload_best.detect_part("Game") == ""
    assert directdownload_best.is_supplementary_label("Game Manual.pdf")
    assert not directdownload_best.is_supplementary_label("Game.7z")
    assert directdownload_best.is_supplementary_url("https://host/manual.PDF")
    assert not directdownload_best.is_supplementary_url("https://host/game.7z")


def test_url_classification() -> None:
    assert directdownload_best.is_file_url("http://host/download.php?file=x")
    assert directdownload_best.is_file_url("https://host/game.7z")
    assert not directdownload_best.is_file_url("ftp://host/game.7z")
    assert not directdownload_best.is_file_url("https://host/page.php")
    assert directdownload_best.is_download_page_url("https://host/repo/psp/game/")
    assert not directdownload_best.is_download_page_url("https://host/repo/psp/game.7z")
    assert not directdownload_best.is_download_page_url("/repo/psp/game/")


def test_anchor_url_prefers_usable_attributes() -> None:
    anchor = BeautifulSoup(
        '<a href="#top" data-href="https://host/game.7z">x</a>', "html.parser"
    ).a
    assert directdownload_best.anchor_url(anchor) == "https://host/game.7z"

    unusable = BeautifulSoup(
        '<a href="javascript:void(0)" data-url="mailto:x@example.com">x</a>',
        "html.parser",
    ).a
    assert directdownload_best.anchor_url(unusable) is None


def test_download_container_fallbacks() -> None:
    listing = BeautifulSoup(
        '<html><body><div class="download-links"><a href="/game.7z">x</a></div></body></html>',
        "html.parser",
    )
    assert directdownload_best.download_container(listing).get("class") == [
        "download-links"
    ]

    empty = BeautifulSoup("<html><body><p>nothing</p></body></html>", "html.parser")
    assert directdownload_best.download_container(empty) is empty.body


def test_collect_links_skips_noise_and_duplicates() -> None:
    html = """
    <html><head><title>Game</title></head><body>
      <div id="acf-content-wrapper"><div class="download-links">
        <div class="row"><a href="/game.7z">Download</a></div>
        <div class="row"><a href="/game.7z">Duplicate</a></div>
        <div class="row"><a href="/report-issue">Report issue</a></div>
        <div class="row"><a href="/manual.pdf">Manual</a></div>
      </div></div>
    </body></html>
    """
    page = directdownload_best.parse_download_page(
        BeautifulSoup(html, "html.parser"), "https://host/repo/game/"
    )
    assert page.title == "Game"
    assert [link.label for link in page.links] == [
        "Download",
        "Manual",
    ]
    assert page.links[0].url == "https://host/game.7z"


def test_page_title_falls_back_to_download_and_parse_default() -> None:
    soup = BeautifulSoup("<html><body><p>none</p></body></html>", "html.parser")
    page = directdownload_best.parse_download_page(soup)
    assert page.title == "download"
    assert page.links == []


def test_select_downloads_without_links() -> None:
    page = directdownload_best.DownloadPage(title="x", links=[])
    assert directdownload_best.select_downloads(page) == []


def test_select_downloads_without_english_marker_uses_all() -> None:
    page = directdownload_best.DownloadPage(
        title="Game",
        links=[
            directdownload_best.DownloadLink(
                url="https://host/game.7z",
                label="Game (Japan).7z",
                context="Japan",
                order=0,
                format="7z",
                language="japanese",
                size_bytes=100,
            )
        ],
    )
    chosen = directdownload_best.select_downloads(page)
    assert [link.label for link in chosen] == ["Game (Japan).7z"]


def test_select_adds_small_files_and_skips_same_release() -> None:
    main = directdownload_best.DownloadLink(
        url="https://host/game.7z",
        label="Game (English).7z",
        context="English",
        order=0,
        format="7z",
        language="english",
        size_bytes=1000,
    )
    extra = directdownload_best.DownloadLink(
        url="https://host/manual.pdf",
        label="Manual",
        context="English",
        order=1,
        format="",
        language="english",
        size_bytes=100,
    )
    same_release = directdownload_best.DownloadLink(
        url="https://host/game2.7z",
        label="Other (English).7z",
        context="English",
        order=2,
        format="7z",
        language="english",
        size_bytes=1000,
    )
    page = directdownload_best.DownloadPage(
        title="Game English", links=[main, extra, same_release]
    )
    chosen = directdownload_best.select_downloads(page)
    assert [link.label for link in chosen] == ["Game (English).7z", "Manual"]


def test_same_site_and_significant_words() -> None:
    assert directdownload_best.same_site(
        "https://www.example.com/a", "https://example.com/b"
    )
    assert directdownload_best.same_site(
        "https://example.com/a", "https://www.example.com/b"
    )
    assert not directdownload_best.same_site(
        "https://a.example/x", "https://b.example/y"
    )
    assert not directdownload_best.same_site("/relative", "https://example.com/y")
    assert directdownload_best.significant_words("The Game English v1.0") == {"game"}


def test_is_stop_error_variants() -> None:
    too_many = directdownload_best.HTTPTooManyRequestsError("429")
    assert directdownload_best.is_stop_error(too_many)

    class WithResponse(Exception):
        response = SimpleNamespace(status_code=403)

    assert directdownload_best.is_stop_error(WithResponse())
    assert directdownload_best.is_stop_error(Exception("HTTP429 from host"))
    assert not directdownload_best.is_stop_error(Exception("connection reset"))


def test_html_looks_blocked_without_title_and_empty() -> None:
    assert not directdownload_best.html_looks_blocked("")
    assert directdownload_best.html_looks_blocked("429 too many requests")
    assert directdownload_best.html_looks_blocked("<html>Checking your browser</html>")
    assert not directdownload_best.html_looks_blocked("<html>All good</html>")


def test_disable_429_retry_drops_only_429() -> None:
    class Retry:
        status_forcelist: ClassVar[list[int]] = [429, 500]

        def new(self, **kwargs):
            return SimpleNamespace(**kwargs)

    adapter = SimpleNamespace(max_retries=Retry())
    session = SimpleNamespace(get_adapter=lambda prefix: adapter)
    directdownload_best.disable_429_retry(session)
    assert adapter.max_retries.status_forcelist == [500]

    no_retry = SimpleNamespace(get_adapter=lambda prefix: SimpleNamespace())
    directdownload_best.disable_429_retry(no_retry)


def test_fetch_html_local_and_blocked(tmp_path, monkeypatch) -> None:
    local = tmp_path / "page.html"
    local.write_text("<html>Game</html>")
    args = make_args(local_html=True)
    assert directdownload_best.fetch_html(args, str(local)) == "<html>Game</html>"

    with pytest.raises(FileNotFoundError):
        directdownload_best.fetch_html(args, str(tmp_path / "absent.html"))

    blocked = SimpleNamespace(text="<title>Access Denied</title>")
    monkeypatch.setattr(directdownload_best.web, "get", lambda args, url: blocked)
    with pytest.raises(directdownload_best.HTTPTooManyRequestsError):
        directdownload_best.fetch_html(make_args(), "https://host/page")


def test_fetch_html_requests_and_selenium(monkeypatch) -> None:
    finished = []
    monkeypatch.setattr(directdownload_best, "pace_links", lambda args: None)
    monkeypatch.setattr(
        directdownload_best, "mark_link_finished", lambda args: finished.append(True)
    )
    monkeypatch.setattr(
        directdownload_best.web,
        "get",
        lambda args, url: SimpleNamespace(text="<html>ok</html>"),
    )
    assert directdownload_best.fetch_html(make_args(), "https://host/page") == (
        "<html>ok</html>"
    )

    monkeypatch.setattr(
        directdownload_best.web, "selenium_get_page", lambda args, url: None
    )
    monkeypatch.setattr(directdownload_best, "reveal_download_links", lambda args: None)
    driver = SimpleNamespace(page_source="<html>selenium</html>")
    args = make_args(selenium=True, driver=driver)
    assert directdownload_best.fetch_html(args, "https://host/page") == (
        "<html>selenium</html>"
    )
    assert finished == [True, True]


def test_wait_for_revealed_links_immediate(monkeypatch) -> None:
    driver = SimpleNamespace(find_elements=lambda by, selector: [object()])
    args = SimpleNamespace(driver=driver)
    assert directdownload_best.wait_for_revealed_links(args, timeout=0) is True
    assert directdownload_best.wait_for_revealed_links(args, timeout=1) is True
    assert (
        directdownload_best.wait_for_revealed_links(
            SimpleNamespace(driver=SimpleNamespace(find_elements=lambda *a: [])),
            timeout=0,
        )
        is False
    )


def test_reveal_download_links_clicks_button(monkeypatch) -> None:
    clicks = []
    monkeypatch.setattr(
        directdownload_best, "wait_for_revealed_links", lambda args: True
    )

    class Driver:
        def find_elements(self, by, selector):
            if selector == directdownload_best.REVEALED_LINK_SELECTOR:
                return []
            if selector == ".acf-get-content-button":
                return ["button"]
            return []

        def execute_script(self, script, button):
            clicks.append((script, button))

    directdownload_best.reveal_download_links(
        SimpleNamespace(selenium=True, driver=Driver())
    )
    assert clicks == [("arguments[0].click();", "button")]

    directdownload_best.reveal_download_links(
        SimpleNamespace(selenium=False, driver=None)
    )
    directdownload_best.reveal_download_links(
        SimpleNamespace(selenium=True, driver=None)
    )


def test_reveal_download_links_retries(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(
        directdownload_best, "time", SimpleNamespace(sleep=lambda s: calls.append(s))
    )
    results = iter([False, True])
    monkeypatch.setattr(
        directdownload_best,
        "wait_for_revealed_links",
        lambda args: next(results),
    )

    class Driver:
        def __init__(self):
            self.clicks = 0
            self.reveal_queries = 0

        def find_elements(self, by, selector):
            if selector == directdownload_best.REVEALED_LINK_SELECTOR:
                self.reveal_queries += 1
                return []
            if selector == ".acf-get-content-button":
                return ["button"]
            return []

        def execute_script(self, script, button):
            self.clicks += 1
            raise RuntimeError("detached")

    driver = Driver()
    directdownload_best.reveal_download_links(
        SimpleNamespace(selenium=True, driver=driver)
    )
    assert calls == [2]
    assert driver.clicks == 2


def test_query_filename_and_output_name_variants() -> None:
    assert directdownload_best.query_filename("https://host/x") == ""
    assert (
        directdownload_best.query_filename(
            "https://host/download.php?file=dir%2FGame.7z"
        )
        == "Game.7z"
    )
    assert directdownload_best.query_filename("https://host/?filename=") == ""
    assert (
        directdownload_best.filename_from_url("https://host/path/Game%20One.7z")
        == "Game One.7z"
    )
    assert directdownload_best.filename_from_url("https://host/") == "download"
    assert directdownload_best.safe_filename("a/b:c*?") == "a-b-c"
    assert directdownload_best.safe_filename("   ") == "download"
    assert directdownload_best.safe_path_component("") == "unknown"
    assert directdownload_best.safe_path_component("a/b") == "a-b"

    link = directdownload_best.DownloadLink(
        url="https://host/download.php?id=1",
        label="Bonus Data",
        context="",
        order=0,
        part="",
        format="7z",
    )
    assert directdownload_best.link_extension(link) == "7z"
    assert directdownload_best.output_name_for_link(link, "Game") == (
        "Game Bonus Data.7z"
    )


def test_download_directory_root_and_suffix() -> None:
    args = make_args()
    assert directdownload_best.download_directory(args, "https://host") == Path(
        "/tmp/host/root"
    )
    assert directdownload_best.download_directory(
        args, "https://host/repo/game.html"
    ) == Path("/tmp/host/repo")
    assert directdownload_best.download_directory(args, "file:///tmp/page.html") == (
        Path("/tmp/local/page")
    )


def test_download_file_uses_destination(monkeypatch, tmp_path) -> None:
    called = []
    monkeypatch.setattr(
        directdownload_best.web,
        "download_url",
        lambda args, url, path: called.append((url, path)) or path,
    )
    args = make_args(prefix=str(tmp_path))
    result = directdownload_best.download_file(
        args,
        "https://host/game.7z",
        output_name="Game.7z",
        page_url="https://host/repo/game/",
    )
    assert result == str(tmp_path / "host" / "game" / "Game.7z")
    assert (tmp_path / "host" / "game").is_dir()
    assert called == [
        ("https://host/game.7z", str(tmp_path / "host" / "game" / "Game.7z"))
    ]


def test_process_url_skips_repeated_and_stopped(monkeypatch) -> None:
    state = directdownload_best.RunState(visited_urls={"https://host/seen"})
    assert directdownload_best.process_url(make_args(), "https://host/seen", state)

    page_url = "https://host/repo/game/"
    state = directdownload_best.RunState(network_stopped=True)
    assert not directdownload_best.process_url(make_args(), page_url, state)
    assert state.remaining_page_urls == [page_url]

    file_url = "https://host/game.7z"
    state = directdownload_best.RunState(network_stopped=True)
    assert not directdownload_best.process_url(make_args(), file_url, state)
    assert state.remaining_page_urls == []


def test_process_url_direct_file_modes(monkeypatch, tmp_path, capsys) -> None:
    url = "https://host/game.7z"

    assert directdownload_best.process_url(
        make_args(select_only=True, prefix=str(tmp_path)), url
    )
    assert capsys.readouterr().out.strip() == url

    blocked = directdownload_best.RunState(downloads_blocked=True)
    assert not directdownload_best.process_url(
        make_args(prefix=str(tmp_path)), url, blocked
    )
    assert blocked.remaining_page_urls == [url]

    monkeypatch.setattr(
        directdownload_best, "download_file", lambda *args, **kwargs: "/tmp/out.7z"
    )
    state = directdownload_best.RunState()
    assert directdownload_best.process_url(make_args(prefix=str(tmp_path)), url, state)
    assert state.files_downloaded == 1
    assert capsys.readouterr().out.strip() == "/tmp/out.7z"

    monkeypatch.setattr(
        directdownload_best, "download_file", lambda *args, **kwargs: None
    )
    state = directdownload_best.RunState()
    assert not directdownload_best.process_url(
        make_args(prefix=str(tmp_path)), url, state
    )
    assert state.files_downloaded == 0


def test_process_url_file_download_errors(monkeypatch, tmp_path) -> None:
    url = "https://host/game.7z"

    def failed(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(directdownload_best, "download_file", failed)
    with pytest.raises(RuntimeError):
        directdownload_best.process_url(make_args(prefix=str(tmp_path)), url)

    def stop(*args, **kwargs):
        raise directdownload_best.HTTPTooManyRequestsError("429")

    monkeypatch.setattr(directdownload_best, "download_file", stop)
    state = directdownload_best.RunState()
    assert not directdownload_best.process_url(
        make_args(prefix=str(tmp_path)), url, state
    )
    assert state.downloads_blocked
    assert state.network_stopped
    assert state.remaining_page_urls == [url]


def test_process_url_fetch_failures(monkeypatch) -> None:
    def stop(args, url):
        raise directdownload_best.HTTPTooManyRequestsError("429")

    monkeypatch.setattr(directdownload_best, "fetch_html", stop)
    state = directdownload_best.RunState()
    assert not directdownload_best.process_url(
        make_args(), "https://host/repo/game/", state
    )
    assert state.remaining_page_urls == ["https://host/repo/game/"]

    def broken(args, url):
        raise RuntimeError("boom")

    monkeypatch.setattr(directdownload_best, "fetch_html", broken)
    with pytest.raises(RuntimeError):
        directdownload_best.process_url(make_args(), "https://host/repo/game/")

    monkeypatch.setattr(directdownload_best, "fetch_html", lambda args, url: "")
    assert not directdownload_best.process_url(make_args(), "https://host/repo/game/")


def test_process_url_pages_without_links(monkeypatch) -> None:
    monkeypatch.setattr(
        directdownload_best,
        "fetch_html",
        lambda args, url: "<html><body><p>nothing</p></body></html>",
    )
    assert not directdownload_best.process_url(make_args(), "https://host/repo/game/")


def test_process_url_nested_listing_without_matches(monkeypatch) -> None:
    rows = [
        site_row(f"Other {index}", f"https://host/repo/psp/other-{index}/")
        for index in range(25)
    ]
    html = str(download_page(*rows, title="DLC List"))
    monkeypatch.setattr(directdownload_best, "fetch_html", lambda args, url: html)
    state = directdownload_best.RunState()
    assert directdownload_best.process_url(
        make_args(),
        "https://host/repo/psp/dlc/",
        state,
        match_terms={"nonexistent"},
    )
    assert state.files_downloaded == 0


def test_process_url_skips_non_file_nested_links(monkeypatch) -> None:
    external = directdownload_best.DownloadLink(
        url="https://elsewhere.example/repo/game/",
        label="External",
        context="English",
        order=0,
        format="",
        language="english",
    )
    file_link = directdownload_best.DownloadLink(
        url="https://host/game.7z",
        label="Game (English).7z",
        context="English",
        order=1,
        format="7z",
        language="english",
    )
    page = directdownload_best.DownloadPage(
        title="Game English", links=[external, file_link]
    )
    monkeypatch.setattr(directdownload_best, "fetch_html", lambda args, url: "x")
    monkeypatch.setattr(
        directdownload_best,
        "parse_download_page",
        lambda soup, base_url=None: page,
    )
    downloads = []
    monkeypatch.setattr(
        directdownload_best,
        "download_file",
        lambda args, url, output_name=None, page_url=None: (
            downloads.append(url) or "/tmp/out.7z"
        ),
    )
    state = directdownload_best.RunState()
    assert directdownload_best.process_url(
        make_args(), "https://host/repo/game/", state
    )
    assert downloads == ["https://host/game.7z"]


def test_process_url_local_html_skips_relative_pages(monkeypatch) -> None:
    relative = directdownload_best.DownloadLink(
        url="/somewhere/",
        label="Relative",
        context="English",
        order=0,
        format="",
        language="english",
    )
    file_link = directdownload_best.DownloadLink(
        url="https://host/game.7z",
        label="Game (English).7z",
        context="English",
        order=1,
        format="7z",
        language="english",
    )
    page = directdownload_best.DownloadPage(
        title="Game English", links=[relative, file_link]
    )
    monkeypatch.setattr(directdownload_best, "fetch_html", lambda args, url: "x")
    monkeypatch.setattr(
        directdownload_best,
        "parse_download_page",
        lambda soup, base_url=None: page,
    )
    monkeypatch.setattr(
        directdownload_best, "download_file", lambda *args, **kwargs: "/tmp/out.7z"
    )
    state = directdownload_best.RunState()
    assert directdownload_best.process_url(
        make_args(local_html=True), "page.html", state
    )
    assert state.files_downloaded == 1


def test_download_selected_without_links() -> None:
    page = directdownload_best.DownloadPage(title="x", links=[])
    state = directdownload_best.RunState()
    assert not directdownload_best.download_selected(
        make_args(), "https://host/page", page, state
    )


def test_download_selected_select_only(capsys) -> None:
    link = directdownload_best.DownloadLink(
        url="https://host/game.7z",
        label="Game (English).7z",
        context="English",
        order=0,
        format="7z",
        language="english",
    )
    page = directdownload_best.DownloadPage(title="Game", links=[link])
    assert directdownload_best.download_selected(
        make_args(select_only=True),
        "https://host/page",
        page,
        directdownload_best.RunState(),
    )
    assert capsys.readouterr().out.strip() == "https://host/game.7z"


def test_download_selected_stops_when_blocked() -> None:
    link = directdownload_best.DownloadLink(
        url="https://host/game.7z",
        label="Game (English).7z",
        context="English",
        order=0,
        format="7z",
        language="english",
    )
    page = directdownload_best.DownloadPage(title="Game", links=[link])
    state = directdownload_best.RunState(downloads_blocked=True)
    assert not directdownload_best.download_selected(
        make_args(), "https://host/page", page, state
    )


def test_download_selected_error_paths(monkeypatch) -> None:
    links = [
        directdownload_best.DownloadLink(
            url="https://host/one.7z",
            label="Game (English).7z",
            context="English",
            order=0,
            format="7z",
            language="english",
        ),
        directdownload_best.DownloadLink(
            url="https://host/two.7z",
            label="Game (English).7z",
            context="English",
            order=1,
            format="7z",
            language="english",
        ),
    ]
    page = directdownload_best.DownloadPage(title="Game", links=links)
    calls = []

    def failing(args, url, output_name=None, page_url=None):
        calls.append(url)
        if len(calls) == 1:
            raise RuntimeError("temporary")
        raise directdownload_best.HTTPTooManyRequestsError("429")

    monkeypatch.setattr(directdownload_best, "download_file", failing)
    state = directdownload_best.RunState()
    assert not directdownload_best.download_selected(
        make_args(), "https://host/page", page, state
    )
    assert state.downloads_blocked
    assert state.remaining_page_urls == ["https://host/page"]
    assert calls == ["https://host/one.7z", "https://host/two.7z"]

    monkeypatch.setattr(
        directdownload_best, "download_file", lambda *args, **kwargs: None
    )
    state = directdownload_best.RunState()
    assert directdownload_best.download_selected(
        make_args(), "https://host/page", page, state
    )
    assert state.files_downloaded == 0


def test_direct_list_helpers(tmp_path) -> None:
    assert directdownload_best.direct_list_files(tmp_path) == []
    (tmp_path / "b.list").write_text("x\n")
    (tmp_path / "a.list").write_text("x\n")
    assert [path.name for path in directdownload_best.direct_list_files(tmp_path)] == [
        "a.list",
        "b.list",
    ]
    assert directdownload_best.read_link_list(tmp_path / "absent.list") == []

    path = tmp_path / "a.list"
    directdownload_best.save_link_list(path, ["one", "two"])
    assert path.read_text() == "one\ntwo\n"
    assert directdownload_best.read_link_list(path) == ["one", "two"]
    directdownload_best.save_link_list(path, [])
    assert not path.exists()
    directdownload_best.save_link_list(path, [])

    assert (
        directdownload_best.direct_list_path("https://host.example/repo/x/", tmp_path)
        == tmp_path / "host.example.list"
    )
    assert directdownload_best.direct_list_path("/local", tmp_path) == (
        tmp_path / "unknown.list"
    )


def test_save_remaining_pages_appends_without_duplicates(tmp_path) -> None:
    first = "https://a.example/repo/one/"
    second = "https://a.example/repo/two/"
    other = "https://b.example/repo/three/"
    written = directdownload_best.save_remaining_pages([first, second, other], tmp_path)
    assert sorted(path.name for path in written) == [
        "a.example.list",
        "b.example.list",
    ]

    path = tmp_path / "a.example.list"
    path.write_text(first)  # no trailing newline
    assert directdownload_best.save_remaining_pages([first, second], tmp_path) == [path]
    assert path.read_text() == f"{first}\n{second}\n"
    assert directdownload_best.save_remaining_pages([first, second], tmp_path) == []


def test_process_direct_lists_handles_files(tmp_path, monkeypatch, caplog) -> None:
    monkeypatch.setattr(directdownload_best, "DIRECT_LIST_ROOT", tmp_path)
    empty = tmp_path / "empty.example.list"
    empty.write_text("\n")
    remaining = tmp_path / "host.example.list"
    remaining.write_text("https://host/repo/one/\nhttps://host/repo/two/\n")

    processed = []

    def process(args, url, state):
        processed.append(url)
        if url.endswith("one/"):
            state.files_downloaded += 1
            return True
        state.network_stopped = True
        return False

    monkeypatch.setattr(directdownload_best, "process_url", process)
    args = make_args()
    state = directdownload_best.RunState()
    directdownload_best.process_direct_lists(args, state)
    assert processed == [
        "https://host/repo/one/",
        "https://host/repo/two/",
    ]
    assert state.files_downloaded == 1
    assert not empty.exists()

    monkeypatch.setattr(directdownload_best, "DIRECT_LIST_ROOT", tmp_path / "none")
    directdownload_best.process_direct_lists(args, state)
    assert "No .list files found" in caplog.text


def test_main_processes_paths_and_saves_remaining(monkeypatch, capsys) -> None:
    args = make_args(selenium=False)
    monkeypatch.setattr(directdownload_best, "parse_args", lambda: args)
    monkeypatch.setattr(
        directdownload_best.shell_utils,
        "gen_paths",
        lambda args: ["https://host/repo/game/"],
    )

    def process(args, url, state):
        state.remaining_page_urls.append(url)
        state.files_downloaded += 1

    monkeypatch.setattr(directdownload_best, "process_url", process)
    saved = []
    monkeypatch.setattr(
        directdownload_best,
        "save_remaining_pages",
        lambda urls: saved.append(list(urls)),
    )
    assert directdownload_best.main() is None
    assert saved == [["https://host/repo/game/"]]
    assert "Total files downloaded: 1" in capsys.readouterr().err


def test_main_drain_backlog_and_selenium_shutdown(monkeypatch) -> None:
    driver = object()
    args = make_args(drain_backlog=True, selenium=True, driver=driver)
    monkeypatch.setattr(directdownload_best, "parse_args", lambda: args)
    called = []
    monkeypatch.setattr(
        directdownload_best,
        "process_direct_lists",
        lambda args, state: called.append("backlog"),
    )
    quit_calls = []
    monkeypatch.setattr(
        directdownload_best.web, "quit_selenium", lambda args: quit_calls.append(args)
    )
    monkeypatch.setattr(
        directdownload_best,
        "print_download_summary",
        lambda state: called.append("summary"),
    )
    assert directdownload_best.main() is None
    assert called == ["backlog", "summary"]
    assert quit_calls == [args]


def test_pace_links_without_sleep_or_last() -> None:
    directdownload_best.pace_links(make_args(sleep_links=0))
    directdownload_best.pace_links(make_args(sleep_links=2))
