#!/usr/bin/env pytest

import importlib.machinery
import importlib.util
import logging
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar

import pytest
from bs4 import BeautifulSoup
from library.data.http_errors import (
    HTTPTooManyRequestsError,
    RecoverableError,
    UnrecoverableError,
)

FIXTURES = Path(__file__).with_name("torrent.best.fixtures")
MODULE_PATH = Path(__file__).with_name("torrent.best")

spec = importlib.util.spec_from_loader(
    "torrent_best",
    importlib.machinery.SourceFileLoader("torrent_best", str(MODULE_PATH)),
)
torrent_best = importlib.util.module_from_spec(spec)
spec.loader.exec_module(torrent_best)


def read_fixture(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


def soup_for(name):
    return BeautifulSoup(read_fixture(name), "html.parser")


def make_row(
    *,
    title,
    age="1 month",
    size="1 GB",
    seeders=1,
    leechers=0,
    completed=0,
    audio=("tr",),
    subtitles=("gb",),
    free=False,
    href=None,
):
    href = href or f"https://example.com/torrent/1-{title.replace(' ', '-').lower()}"

    def flags(codes):
        return "&nbsp;".join(
            f'<a title="{title}"><i class="fa flag-icon flag-icon-{code}"></i></a>'
            for code in codes
        )

    star = '<i class="fa fa-star text-gold"></i>' if free else ""
    return f"""
    <tr>
        <td><i class="fa fa-film torrent-icon"></i></td>
        <td>
            <div class="torrent-file">
                <a href="{href}" class="torrent-filename">{title}</a>
                <div class="badge-extra"><strong>Audio:</strong> {flags(audio)}</div>
                <div class="badge-extra"><strong>Sub:</strong> {flags(subtitles)}</div>
                {star}
            </div>
        </td>
        <td><a href="https://example.com/download/torrent/1.torrent" class="torrent-download-icon"></a></td>
        <td>{age}</td>
        <td>{size}</td>
        <td>{seeders}</td>
        <td>{leechers}</td>
        <td>{completed}</td>
    </tr>
    """


def make_table(*rows):
    return BeautifulSoup(
        f"""
        <table>
            <thead>
                <tr>
                    <th>Type</th>
                    <th class="torrents-filename">Name</th>
                    <th>Download</th>
                    <th>Age</th>
                    <th>Size</th>
                    <th>Seeders</th>
                    <th>Leechers</th>
                    <th>Completed</th>
                </tr>
            </thead>
            <tbody>{"".join(rows)}</tbody>
        </table>
        """,
        "html.parser",
    )


def nexusphp_table(*rows):
    """NexusPHP browse layout: image-only colhead cells and nested name tables."""
    return BeautifulSoup(
        f"""
        <table class="torrents" cellspacing="0" cellpadding="5" width="100%">
            <tr>
                <td class="colhead">Type</td>
                <td class="colhead"><a href="?sort=1">Name</a></td>
                <td class="colhead"><a href="?sort=3"><img alt="comments" title="Number of comments"></a></td>
                <td class="colhead"><a href="?sort=4"><img alt="time" title="Time added"></a></td>
                <td class="colhead"><a href="?sort=5"><img alt="size" title="Size"></a></td>
                <td class="colhead"><a href="?sort=7"><img alt="seeders" title="Number of seeders"></a></td>
                <td class="colhead"><a href="?sort=8"><img alt="leechers" title="Number of leechers"></a></td>
                <td class="colhead"><a href="?sort=6"><img alt="snatched" title="Number of snatched"></a></td>
            </tr>
            {"".join(rows)}
        </table>
        """,
        "html.parser",
    )


def nexusphp_row(
    torrent_id,
    name,
    *,
    seeders=1,
    leechers=0,
    completed=0,
    size="1 GB",
    age="1 day",
):
    return f"""
    <tr>
        <td class="rowfollow">Movie</td>
        <td class="rowfollow" width="100%"><table class="torrentname"><tr><td class="embedded">
            <a href="details.php?id={torrent_id}&amp;hit=1"><b>{name}</b></a>
        </td></tr></table></td>
        <td class="rowfollow"><a href="details.php?id={torrent_id}&amp;hit=1&amp;cmtpage=1">3</a></td>
        <td class="rowfollow nowrap">{age}</td>
        <td class="rowfollow">{size}</td>
        <td class="rowfollow">{seeders}</td>
        <td class="rowfollow">{leechers}</td>
        <td class="rowfollow">{completed}</td>
        <td class="embedded">
            <a href="download.php?id={torrent_id}"><img class="download" alt="download" title="Download torrent"></a>
        </td>
    </tr>
    """


def torrent_page(subtitle_rows=""):
    return BeautifulSoup(
        f"""
        <table>
            <tbody>
                <tr><td><strong>Title</strong></td><td>Night of the Living Dead 1968 1080p BluRay</td></tr>
                <tr>
                    <td><strong>Download</strong></td>
                    <td><a class="btn btn-primary" href="https://example.com/download/torrent/99.night.of.the.living.dead.1968.torrent">Download Torrent</a></td>
                </tr>
                <tr>
                    <td><strong>Subtitles</strong></td>
                    <td>
                        <table>
                            <thead>
                                <tr><th>Language</th><th>Download</th><th>Size</th><th>Downloads</th><th>Uploaded</th></tr>
                            </thead>
                            <tbody>{subtitle_rows}</tbody>
                        </table>
                    </td>
                </tr>
            </tbody>
        </table>
        """,
        "html.parser",
    )


def subtitle_row(code, name, age, downloads=0, sid=1):
    return f"""
    <tr>
        <td><i class="fa flag-icon flag-icon-{code}"></i> {name}</td>
        <td><a class="btn" href="https://example.com/download/subtitle/{sid}-{name.lower()}.srt">Download</a></td>
        <td>10 KB</td>
        <td>{downloads}</td>
        <td>{age}</td>
    </tr>
    """


def test_parse_size_and_age():
    assert torrent_best.parse_size("4.3 GB") == pytest.approx(4.3 * 1024**3)
    assert torrent_best.parse_size("82.00 KB") == pytest.approx(82 * 1024)
    assert torrent_best.parse_size("7.52 GiB") == pytest.approx(7.52 * 1024**3)
    assert torrent_best.parse_size("garbage") == 0

    assert torrent_best.age_years_from_text("4 months") == pytest.approx(4 * 30 / 365)
    assert torrent_best.age_years_from_text("3 days 18 hours") == pytest.approx(
        3.75 / 365
    )
    assert torrent_best.age_years_from_text("9 years ago") == pytest.approx(9)
    assert torrent_best.age_years_from_text("2d ago") == pytest.approx(2 / 365)
    assert torrent_best.age_years_from_text("3h ago") == pytest.approx(3 / 24 / 365)
    assert torrent_best.age_years_from_text("1mo ago") == pytest.approx(30 / 365)
    assert torrent_best.age_years_from_text("2y ago") == pytest.approx(2)
    assert torrent_best.age_years_from_text("not a date") is None


def test_age_years_from_absolute_date():
    now = datetime(2026, 11, 26, 18, 1, 15)

    assert torrent_best.age_years_from_text(
        "2026-11-26 16:01:15", now=now
    ) == pytest.approx(2 / 24 / 365)
    assert torrent_best.age_years_from_text(
        "2026-11-25 18:01:15", now=now
    ) == pytest.approx(1 / 365)
    assert torrent_best.age_years_from_text("2026-11-2716:01:15", now=now) == 0
    assert torrent_best.age_years_from_text("not a date", now=now) is None


def test_movie_page_picks_1080p_row():
    candidate = torrent_best.best_torrent_from_soup(
        soup_for("movie_page.html"),
        "https://example.com/movie/night-of-the-living-dead-1968",
    )

    assert candidate is not None
    assert candidate.title.startswith("Night of the Living Dead 1968 1080p")
    assert (
        candidate.url
        == "https://example.com/torrent/71272-night-of-the-living-dead-1968-1080p-bluray-aac20-x264-public"
    )
    assert candidate.seeders == 2


def test_seeders_are_required():
    table = make_table(
        make_row(
            title="4K recent free",
            age="1 day",
            size="2 GB",
            seeders=0,
            subtitles=("gb",),
            free=True,
        ),
        make_row(title="Old seeded 480p", age="10 years", size="700 MB", seeders=1),
    )
    candidate = torrent_best.best_torrent_from_soup(table)
    assert candidate.title == "Old seeded 480p"


def test_english_subtitles_break_ties_before_score():
    table = make_table(
        make_row(
            title="No English but great",
            age="1 day",
            size="1 GB",
            seeders=10,
            completed=500,
            audio=("tr", "en"),
            subtitles=("fr", "de", "es"),
        ),
        make_row(
            title="English but mediocre",
            age="10 years",
            size="10 GB",
            seeders=1,
            completed=0,
            audio=("tr",),
            subtitles=("gb",),
        ),
    )
    candidate = torrent_best.best_torrent_from_soup(table)
    assert candidate.title == "English but mediocre"


def test_sort_torrent_rows_matches_comparator():
    rows = make_table(
        make_row(title="low", seeders=1, age="10 years", size="20 GB"),
        make_row(title="high", seeders=8, age="1 day", size="1 GB", completed=100),
    ).find_all("tr")[1:]
    columns = torrent_best.DEFAULT_COLUMNS
    ordered = torrent_best.sort_torrent_rows(rows, columns)
    assert ordered[0].select_one("a.torrent-filename").get_text(strip=True) == "high"


def test_table_without_thead_uses_default_columns():
    page = BeautifulSoup(
        f"<table><tbody>{make_row(title='No header table', seeders=3)}</tbody></table>",
        "html.parser",
    )
    candidate = torrent_best.best_torrent_from_soup(page)
    assert candidate is not None
    assert candidate.title == "No header table"
    assert candidate.seeders == 3


def test_generic_table_without_site_specific_classes():
    page = BeautifulSoup(
        """
        <table>
            <thead><tr><th>File</th><th>Age</th><th>Size</th><th>S</th><th>L</th><th>C</th></tr></thead>
            <tbody>
                <tr>
                    <td><a href="https://example.com/torrent/7-generic-movie">Generic Movie 1080p</a></td>
                    <td>2 days</td><td>2 GB</td><td>5</td><td>0</td><td>100</td>
                </tr>
            </tbody>
        </table>
        """,
        "html.parser",
    )
    candidate = torrent_best.best_torrent_from_soup(page)
    assert candidate is not None
    assert candidate.title == "Generic Movie 1080p"
    assert candidate.url == "https://example.com/torrent/7-generic-movie"
    assert candidate.columns["seeders"] == 3
    assert candidate.columns["completed"] == 5


def test_free_download_bonus():
    page = make_table(
        make_row(title="plain", seeders=2),
        make_row(title="free", seeders=2, free=True),
    )
    candidate = torrent_best.best_torrent_from_soup(page)
    assert candidate.title == "free"


def test_related_torrents_panel():
    soup = soup_for("related_torrents_panel.html")
    candidate = torrent_best.best_torrent_from_soup(
        soup, "https://example.com/movie/29620-muslum-2018"
    )

    assert candidate is not None
    assert candidate.title == "Nosferatu 1922 1080p BluRay DTS H.264-PUBLIC"
    assert (
        candidate.url
        == "https://example.com/torrent/29620-nosferatu-1922-1080p-bluray-dts-h264-public"
    )
    assert candidate.columns["seeders"] == 5
    assert candidate.columns["completed"] == 7


def test_detail_link_does_not_require_torrent_path():
    html = read_fixture("related_torrents_panel.html").replace(
        "https://example.com/torrent/29620-nosferatu-1922-1080p-bluray-dts-h264-public",
        "https://example.com/t/29620-nosferatu-1922-1080p-bluray-dts-h264-public",
    )
    candidate = torrent_best.best_torrent_from_soup(BeautifulSoup(html, "html.parser"))
    assert (
        candidate.url
        == "https://example.com/t/29620-nosferatu-1922-1080p-bluray-dts-h264-public"
    )


def test_detect_torrent_pages_by_content_not_url():
    group_url = "https://example.com/torrents.php?id=4937"
    detail_url = "https://example.com/torrents.php?id=4937&torrentid=502"

    assert not torrent_best.is_torrent_detail_page(soup_for("group_page.html"))
    assert torrent_best.is_torrent_detail_page(
        BeautifulSoup(
            '<html><body><a href="torrents.php?action=download&id=502">DL</a></body></html>',
            "html.parser",
        )
    )
    assert not torrent_best.is_torrent_url(group_url)
    assert torrent_best.is_torrent_url(detail_url)


def test_gazelle_group_page_table_layout():
    soup = soup_for("group_page.html")
    candidate = torrent_best.best_torrent_from_soup(
        soup, "https://example.com/torrents.php?id=4937"
    )

    assert candidate is not None
    assert candidate.title == "Ubuntu 24.04.1 Desktop amd64"
    assert candidate.url == "https://example.com/torrents.php?id=4937&torrentid=502"
    assert candidate.seeders == 12
    assert candidate.columns["size"] == 1
    assert candidate.columns["completed"] == 2
    assert candidate.columns["seeders"] == 3
    assert candidate.columns["leechers"] == 4
    assert candidate.download_url == (
        "https://example.com/torrents.php?action=download&id=502&authkey=abc&torrent_pass=xyz"
    )
    assert torrent_best.candidate_uses_direct_download(candidate)
    assert len(torrent_best.table_rows(soup.select_one("table.torrent_table"))) == 4


def test_process_gazelle_group_page_uses_action_download(monkeypatch, tmp_path):
    group_url = "https://example.com/torrents.php?id=4937"
    pages = {group_url: read_fixture("group_page.html")}
    downloads = []

    def fake_fetch(args, url):
        return pages[url]  # any detail-page fetch fails the test with KeyError

    def fake_download(args, url, output_name=None):
        downloads.append((url, output_name))
        return str(tmp_path / output_name)

    monkeypatch.setattr(torrent_best, "fetch_html", fake_fetch)
    monkeypatch.setattr(torrent_best, "download_file", fake_download)

    args = SimpleNamespace(local_html=False, select_only=False, prefix=str(tmp_path))
    state = torrent_best.RunState()
    torrent_best.process_url(args, group_url, state)

    assert downloads == [
        (
            "https://example.com/torrents.php?action=download&id=502&authkey=abc&torrent_pass=xyz",
            "502 Ubuntu 24.04.1 Desktop amd64.torrent",
        )
    ]
    assert state.torrents_downloaded == 1
    assert state.remaining_torrent_urls == []


def test_horror_torrents_are_reported_and_skipped(monkeypatch, tmp_path, capsys):
    group_url = "https://example.com/torrents.php?id=4937"
    pages = {group_url: read_fixture("group_page.html")}
    downloads = []

    def fake_fetch(args, url):
        return pages[url]

    def fake_download(args, url, output_name=None):
        downloads.append((url, output_name))
        return str(tmp_path / output_name)

    monkeypatch.setattr(torrent_best, "fetch_html", fake_fetch)
    monkeypatch.setattr(torrent_best, "download_file", fake_download)

    args = SimpleNamespace(local_html=False, select_only=False, prefix=str(tmp_path))
    state = torrent_best.RunState()
    handled = torrent_best.process_url(args, group_url, state)

    assert handled is True
    assert downloads == [
        (
            "https://example.com/torrents.php?action=download&id=502&authkey=abc&torrent_pass=xyz",
            "502 Ubuntu 24.04.1 Desktop amd64.torrent",
        )
    ]
    assert (
        "Horror: https://example.com/torrents.php?id=4937&torrentid=504"
        in capsys.readouterr().err
    )
    assert state.torrents_downloaded == 1


def test_horror_activity_cards_are_reported_and_skipped(capsys):
    soup = soup_for("group_page_cards.html")
    candidates = torrent_best.torrent_candidates(
        soup, "https://example.com/torrents.php?id=4937"
    )

    assert torrent_best.report_horror_torrents(candidates) == [
        "https://example.com/torrents.php?id=4937&torrentid=604"
    ]
    assert (
        "Horror: https://example.com/torrents.php?id=4937&torrentid=604"
        in capsys.readouterr().err
    )
    assert torrent_best.best_from_candidates(candidates).url == (
        "https://example.com/torrents.php?id=4937&torrentid=601"
    )


def test_gazelle_group_page_activity_cards():
    soup = soup_for("group_page_cards.html")
    candidate = torrent_best.best_torrent_from_soup(
        soup, "https://example.com/torrents.php?id=4937"
    )

    assert candidate is not None
    assert candidate.title == "Ubuntu 24.04.1 Desktop amd64"
    assert candidate.url == "https://example.com/torrents.php?id=4937&torrentid=601"
    assert candidate.seeders == 15
    assert candidate.download_url == (
        "https://example.com/torrents.php?action=download&id=601&authkey=abc&torrent_pass=xyz"
    )
    assert torrent_best.candidate_uses_direct_download(candidate)


def test_process_gazelle_detail_page_names_action_download(monkeypatch, tmp_path):
    detail_url = "https://example.com/torrents.php?id=4937&torrentid=502"
    pages = {
        detail_url: """
        <html><body>
            <h1>Ubuntu 24.04.1 Desktop amd64</h1>
            <a href="torrents.php?action=download&amp;id=502&amp;authkey=abc&amp;torrent_pass=xyz">DL</a>
        </body></html>
        """
    }
    downloads = []

    def fake_fetch(args, url):
        return pages[url]

    def fake_download(args, url, output_name=None):
        downloads.append((url, output_name))
        return str(tmp_path / output_name)

    monkeypatch.setattr(torrent_best, "fetch_html", fake_fetch)
    monkeypatch.setattr(torrent_best, "download_file", fake_download)

    args = SimpleNamespace(local_html=False, select_only=False, prefix=str(tmp_path))
    state = torrent_best.RunState()
    torrent_best.process_url(args, detail_url, state)

    assert downloads == [
        (
            "https://example.com/torrents.php?action=download&id=502&authkey=abc&torrent_pass=xyz",
            "502 Ubuntu 24.04.1 Desktop amd64.torrent",
        )
    ]
    assert state.torrents_downloaded == 1


def test_parse_action_download_link_prefers_current_torrent():
    page = BeautifulSoup(
        """
        <html><body>
            <h1>Ubuntu 24.04.1 Desktop amd64</h1>
            <a href="torrents.php?action=download&amp;id=501">DL 501</a>
            <a href="torrents.php?action=download&amp;id=502">DL 502</a>
        </body></html>
        """,
        "html.parser",
    )
    details = torrent_best.parse_torrent_page(
        page,
        "https://example.com/torrents.php?id=4937&torrentid=502",
    )

    assert details.title == "Ubuntu 24.04.1 Desktop amd64"
    assert (
        details.download_url
        == "https://example.com/torrents.php?action=download&id=502"
    )


def test_parse_details_php_page_uses_download_php_link():
    details = torrent_best.parse_details_php_page(
        soup_for("details_php_page.html"),
        "https://example.com/details.php?id=5123",
    )

    assert details.title == "Ubuntu 24.04.1 Desktop amd64"
    assert details.download_url == (
        "https://example.com/download.php?id=5123&type=torrent&passkey=abc"
    )
    assert details.subtitle_url is None
    assert details.is_english_subtitle is False


def test_parse_details_php_page_without_download_link():
    page = BeautifulSoup(
        "<html><body><h1>Nothing here</h1></body></html>", "html.parser"
    )
    details = torrent_best.parse_details_php_page(
        page, "https://example.com/details.php?id=1"
    )

    assert details.download_url is None


def test_details_php_url_detection():
    assert torrent_best.is_details_php_url("https://example.com/details.php?id=5123")
    assert torrent_best.is_details_php_url(
        "https://example.com/torrents-details.php?id=2084"
    )
    assert torrent_best.is_details_php_url(
        "https://example.com/torrent-details.php?id=2084"
    )
    assert not torrent_best.is_details_php_url("https://example.com/details.php")
    assert not torrent_best.is_details_php_url("https://example.com/torrent/5123")
    assert not torrent_best.is_details_php_url(
        "https://example.com/userdetails.php?id=5123"
    )

    assert torrent_best.is_torrent_detail_link(
        "https://example.com/details.php?id=5123"
    )
    assert torrent_best.is_torrent_detail_link(
        "https://example.com/torrents-details.php?id=5123&hit=1"
    )
    assert not torrent_best.is_torrent_detail_link(
        "https://example.com/userdetails.php?id=5123"
    )
    assert not torrent_best.is_torrent_detail_link(
        "https://example.com/download.php?id=5123"
    )


def test_download_php_links_are_downloads():
    assert torrent_best.is_download_href("https://example.com/download.php?id=1")
    assert torrent_best.is_download_href(
        "https://example.com/download.php/1/movie.torrent"
    )
    assert torrent_best.is_download_href(
        "https://example.com/torrents-download.php?id=1"
    )
    assert not torrent_best.is_download_href(
        "https://example.com/downloadsubs.php?torrentid=1"
    )


def test_nexusphp_browse_table_candidates():
    soup = nexusphp_table(
        nexusphp_row(
            "101",
            "Test Movie 2020 1080p",
            seeders=1,
            completed=100,
            age="1 day",
            size="1 GB",
        ),
        nexusphp_row(
            "102",
            "Test Movie 2020 720p",
            seeders=50,
            completed=0,
            age="5 years",
            size="10 GB",
        ),
    )
    base_url = "https://example.com/torrents.php"

    tables = torrent_best.find_torrent_tables(soup)
    assert len(tables) == 1

    candidates = torrent_best.torrent_candidates(soup, base_url)
    assert len(candidates) == 2
    by_id = {
        torrent_best.torrent_id_from_url(candidate.url): candidate
        for candidate in candidates
    }

    first = by_id["101"]
    assert first.title == "Test Movie 2020 1080p"
    assert first.url == "https://example.com/details.php?id=101&hit=1"
    assert first.columns["filename"] == 1
    assert first.columns["age"] == 3
    assert first.columns["size"] == 4
    assert first.columns["seeders"] == 5
    assert first.columns["leechers"] == 6
    assert first.columns["completed"] == 7
    assert first.download_url == "https://example.com/download.php?id=101"
    assert torrent_best.candidate_uses_direct_download(first)

    assert torrent_best.best_torrent_from_soup(soup, base_url).url == (
        "https://example.com/details.php?id=101&hit=1"
    )


def test_process_nexusphp_browse_downloads_directly(monkeypatch, tmp_path):
    listing_url = "https://example.com/torrents.php"
    html = str(
        nexusphp_table(
            nexusphp_row("101", "Test Movie 2020 1080p", seeders=2, completed=7)
        )
    )
    downloads = []

    monkeypatch.setattr(torrent_best, "fetch_html", lambda args, url: html)

    def fake_download(args, url, output_name=None):
        downloads.append((url, output_name))
        return str(tmp_path / output_name)

    monkeypatch.setattr(torrent_best, "download_file", fake_download)

    args = SimpleNamespace(local_html=False, select_only=False, prefix=str(tmp_path))
    state = torrent_best.RunState()
    torrent_best.process_url(args, listing_url, state)

    assert downloads == [
        (
            "https://example.com/download.php?id=101",
            "101 Test Movie 2020 1080p.torrent",
        )
    ]
    assert state.torrents_downloaded == 1
    assert state.remaining_torrent_urls == []


def test_nexusphp_details_page_is_detected():
    page = BeautifulSoup(
        """
        <html><body>
          <h1 id="top">Test Movie 2020</h1>
          <table>
            <tr><td class="rowhead">Download</td><td class="rowfollow">
              <a href="download.php?id=101">Test.Movie.2020.torrent</a>
              <a title="Download" href="download.php?id=101"><img class="dt_download" alt="download"></a>
            </td></tr>
          </table>
        </body></html>
        """,
        "html.parser",
    )

    assert torrent_best.is_torrent_detail_page(page)
    details = torrent_best.parse_details_php_page(
        page, "https://example.com/details.php?id=101"
    )
    assert details.title == "Test Movie 2020"
    assert details.download_url == "https://example.com/download.php?id=101"


def test_torrenttrader_details_page_is_detected():
    page = BeautifulSoup(
        """
        <html><body>
          <h1>Some Movie</h1>
          <div id="downloadbox">
            <a href="download.php?id=2084&amp;name=some.movie.torrent"><img src="dl.png" alt=""></a>
            <a href="download.php?id=2084&amp;name=some.movie.torrent">Download torrent</a>
          </div>
          <fieldset class="download"><legend>Details</legend>
            <table>
              <tr><td><b>Info Hash:</b></td><td>abc</td></tr>
              <tr><td><b>Name:</b></td><td>Some Movie</td></tr>
            </table>
          </fieldset>
        </body></html>
        """,
        "html.parser",
    )

    assert torrent_best.is_torrent_detail_page(page)


@pytest.mark.parametrize(
    ("page_url", "html", "expected_download", "expected_name"),
    [
        pytest.param(
            "https://example.com/details.php?id=101",
            """
            <html><body>
              <h1 id="top">Test Movie 2020</h1>
              <a href="download.php?id=101">Test.Movie.2020.torrent</a>
              <a title="Download" href="download.php?id=101"><img class="dt_download" alt="download"></a>
            </body></html>
            """,
            "https://example.com/download.php?id=101",
            "101 Test Movie 2020.torrent",
            id="nexusphp",
        ),
        pytest.param(
            "https://example.com/torrents-details.php?id=2084",
            """
            <html><body>
              <h1>Some Movie</h1>
              <div id="downloadbox">
                <a href="download.php?id=2084&amp;name=some.movie.torrent"><img src="dl.png" alt=""></a>
                <a href="download.php?id=2084&amp;name=some.movie.torrent">Download torrent</a>
              </div>
            </body></html>
            """,
            "https://example.com/download.php?id=2084&name=some.movie.torrent",
            "2084 Some Movie.torrent",
            id="torrenttrader",
        ),
    ],
)
def test_process_nexusphp_and_torrenttrader_details_pages(
    monkeypatch, tmp_path, page_url, html, expected_download, expected_name
):
    monkeypatch.setattr(torrent_best, "fetch_html", lambda args, url: html)
    downloads = []

    def fake_download(args, url, output_name=None):
        downloads.append((url, output_name))
        return str(tmp_path / output_name)

    monkeypatch.setattr(torrent_best, "download_file", fake_download)

    args = SimpleNamespace(local_html=False, select_only=False, prefix=str(tmp_path))
    state = torrent_best.RunState()
    torrent_best.process_url(args, page_url, state)

    assert downloads == [(expected_download, expected_name)]
    assert state.torrents_downloaded == 1
    assert state.remaining_torrent_urls == []


def test_process_details_php_page_downloads_download_php_link(monkeypatch, tmp_path):
    details_url = "https://example.com/details.php?id=5123"
    pages = {details_url: read_fixture("details_php_page.html")}
    downloads = []

    def fake_fetch(args, url):
        assert url == details_url
        return pages[url]

    def fake_download(args, url, output_name=None):
        downloads.append((url, output_name))
        return str(tmp_path / output_name)

    monkeypatch.setattr(torrent_best, "fetch_html", fake_fetch)
    monkeypatch.setattr(torrent_best, "download_file", fake_download)

    args = SimpleNamespace(local_html=False, select_only=False, prefix=str(tmp_path))
    state = torrent_best.RunState()
    torrent_best.process_url(args, details_url, state)

    assert downloads == [
        (
            "https://example.com/download.php?id=5123&type=torrent&passkey=abc",
            "5123 Ubuntu 24.04.1 Desktop amd64.torrent",
        )
    ]
    assert state.torrents_downloaded == 1
    assert state.remaining_torrent_urls == []


def test_details_php_page_is_queued_when_network_stopped():
    args = SimpleNamespace(local_html=False, select_only=False, prefix="/tmp")
    state = torrent_best.RunState(network_stopped=True)

    assert (
        torrent_best.process_url(args, "https://example.com/details.php?id=5123", state)
        is False
    )
    assert state.remaining_torrent_urls == [
        "https://example.com/details.php?id=5123"
    ]


def test_torrent_page_without_downloadable_subtitle():
    details = torrent_best.parse_torrent_page(soup_for("torrent_no_subtitle.html"))

    assert details.title == "Ubuntu 24.04.1 Desktop amd64"
    assert details.download_url.endswith(
        "/download/torrent/54104.ubuntu.24.04.1.desktop.amd64.torrent"
    )
    assert details.subtitle_url is None
    assert details.is_english_subtitle is False


def test_torrent_page_with_downloadable_subtitle():
    details = torrent_best.parse_torrent_page(soup_for("torrent_with_subtitle.html"))

    assert details.title == "Metropolis 1927 720p BluRay AAC H.264"
    assert details.download_url.endswith(
        "/download/torrent/17357.metropolis.1927.720p.bluray.aac.h.264.torrent"
    )
    assert details.subtitle_url.endswith(
        "/download/subtitle/16103-metropolis-1927-720p-bluray-aac-h264-english-subtitle.srt"
    )
    assert details.subtitle_age_years == pytest.approx(9)


def test_newest_english_subtitle_wins():
    page = torrent_page(
        subtitle_row("gb", "English", "8 years ago", downloads=100, sid=1)
        + subtitle_row("fr", "French", "1 day ago", downloads=999, sid=2)
        + subtitle_row("gb", "English", "2 months ago", downloads=2, sid=3)
    )
    details = torrent_best.parse_torrent_page(page)

    assert details.subtitle_url.endswith("/download/subtitle/3-english.srt")
    assert details.subtitle_age_years == pytest.approx(2 * 30 / 365)


def test_process_url_selects_then_downloads_torrent_and_subtitle(monkeypatch, tmp_path):
    pages = {
        "https://example.com/movie/night-of-the-living-dead-1968": read_fixture(
            "movie_page.html"
        ),
        "https://example.com/torrent/71272-night-of-the-living-dead-1968-1080p-bluray-aac20-x264-public": read_fixture(
            "torrent_with_subtitle.html"
        ),
    }
    downloaded = []

    monkeypatch.setattr(torrent_best, "fetch_html", lambda args, url: pages[url])
    monkeypatch.setattr(
        torrent_best,
        "download_file",
        lambda args, url, output_name=None: (
            downloaded.append(url)
            or str(tmp_path / torrent_best.filename_from_url(url))
        ),
    )

    args = SimpleNamespace(local_html=False, select_only=False, prefix=str(tmp_path))
    state = torrent_best.RunState()
    torrent_best.process_url(
        args, "https://example.com/movie/night-of-the-living-dead-1968", state
    )

    assert downloaded == [
        "https://example.com/download/torrent/17357.metropolis.1927.720p.bluray.aac.h.264.torrent",
        "https://example.com/download/subtitle/16103-metropolis-1927-720p-bluray-aac-h264-english-subtitle.srt",
    ]
    assert state.torrents_downloaded == 1


def test_print_download_summary(capsys):
    torrent_best.print_download_summary(torrent_best.RunState(torrents_downloaded=4))

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "Total .torrent files downloaded: 4\n"


def test_iso_page_selects_and_extracts_direct_download():
    candidate = torrent_best.best_torrent_from_soup(
        soup_for("iso_page.html"),
        "https://example.com/isos/12372",
    )

    assert candidate is not None
    assert candidate.url == "https://example.com/torrents/33910"
    assert candidate.download_url == "https://example.com/torrents/33910/download"
    assert candidate.title == "Ubuntu 24.04.1 Desktop amd64"
    assert candidate.columns["size"] == 2
    assert candidate.columns["seeders"] == 3
    assert candidate.columns["completed"] == 5
    assert candidate.columns["age"] == 6
    assert torrent_best.candidate_uses_direct_download(candidate)


def test_process_iso_page_uses_download_link_without_torrents_page(
    monkeypatch, tmp_path
):
    iso_url = "https://example.com/isos/12372"
    pages = {iso_url: read_fixture("iso_page.html")}
    downloads = []

    def fake_fetch(args, url):
        return pages[url]  # any /torrents/ fetch fails the test with KeyError

    def fake_download(args, url, output_name=None):
        downloads.append((url, output_name))
        return str(tmp_path / output_name)

    monkeypatch.setattr(torrent_best, "fetch_html", fake_fetch)
    monkeypatch.setattr(torrent_best, "download_file", fake_download)

    args = SimpleNamespace(local_html=False, select_only=False, prefix=str(tmp_path))
    state = torrent_best.RunState()
    torrent_best.process_url(args, iso_url, state)

    assert downloads == [
        (
            "https://example.com/torrents/33910/download",
            "33910 Ubuntu 24.04.1 Desktop amd64.torrent",
        )
    ]
    assert state.torrents_downloaded == 1
    assert state.remaining_torrent_urls == []


def test_grouped_similar_torrents_table():
    soup = soup_for("similar_torrents_grouped.html")
    base_url = "https://example.com/movies/m-other-1999"
    tables = torrent_best.find_torrent_tables(soup)

    assert len(tables) == 1
    assert len(torrent_best.table_rows(tables[0])) == 3

    candidates = torrent_best.torrent_candidates(soup, base_url)
    assert len(candidates) == 3
    by_id = {
        torrent_best.torrent_id_from_url(candidate.url): candidate
        for candidate in candidates
    }

    full_disc = by_id["29726"]
    assert full_disc.title == "M/OTHER 1999 576p FRA DVD PAL DD 2.0 DIY-ADC"
    assert full_disc.columns["size"] == ".torrent-search--grouped__size"
    assert torrent_best.get_size_mb(full_disc.row, full_disc.columns) == pytest.approx(
        7.52 * 1024
    )
    assert torrent_best.get_seeders(full_disc.row, full_disc.columns) == 4
    assert torrent_best.get_completed(full_disc.row, full_disc.columns) == 3
    assert torrent_best.get_age_years(
        full_disc.row, full_disc.columns
    ) == pytest.approx(2 / 365)
    assert full_disc.download_url == "https://example.com/torrents/download/29726"
    assert torrent_best.candidate_uses_direct_download(full_disc)
    assert torrent_best.get_resolution_rank(full_disc.row) == 10
    assert (
        torrent_best.get_resolution_rank(by_id["29727"].row) == 10
    )  # inherits its tbody type

    assert by_id["14960"].seeders == 5
    assert by_id["14960"].download_url == "https://example.com/torrents/download/14960"
    assert (
        torrent_best.best_torrent_from_soup(soup, base_url).url
        == "https://example.com/torrents/14960"
    )


def test_unit3d_similar_list_candidates():
    soup = soup_for("unit3d_similar_list.html")
    base_url = "https://example.com/torrents/similar/1.12345"

    assert not torrent_best.is_torrent_detail_page(soup)
    assert torrent_best.is_listing_url(base_url)

    candidates = torrent_best.torrent_candidates(soup, base_url)
    assert len(candidates) == 5
    by_id = {
        torrent_best.torrent_id_from_url(candidate.url): candidate
        for candidate in candidates
    }

    freeleech = by_id["299261"]
    assert (
        freeleech.title
        == "REPACK 2160p AMZN WEB-DL DD+ 5.1 Atmos DV HDR10+ H.265-CHORTLE"
    )
    assert freeleech.url == "https://example.com/torrents/299261"
    assert freeleech.download_url == "https://example.com/torrents/download/299261"
    assert torrent_best.candidate_uses_direct_download(freeleech)
    assert torrent_best.get_seeders(freeleech.row, freeleech.columns) == 124
    assert torrent_best.get_completed(freeleech.row, freeleech.columns) == 64
    assert torrent_best.get_size_mb(freeleech.row, freeleech.columns) == pytest.approx(
        18.86 * 1024
    )
    assert torrent_best.get_age_years(
        freeleech.row, freeleech.columns
    ) == pytest.approx(2 / 365)
    assert torrent_best.has_free_download(freeleech.row)
    assert not torrent_best.has_free_download(by_id["299336"].row)

    assert torrent_best.get_resolution_rank(by_id["299900"].row) == 10

    best = torrent_best.best_torrent_from_soup(soup, base_url)
    assert best.url == "https://example.com/torrents/299267"
    assert best.seeders == 266


def test_detail_page_with_similar_rows_stays_detail():
    html = read_fixture("torrent_with_subtitle.html") + read_fixture(
        "unit3d_similar_list.html"
    )
    soup = BeautifulSoup(html, "html.parser")

    assert torrent_best.is_torrent_detail_page(soup)


def test_unit3d_browse_table_candidates():
    soup = soup_for("unit3d_browse_table.html")
    base_url = "https://example.com/torrents/browse/index/query/Test%25202099"

    assert not torrent_best.is_torrent_detail_page(soup)
    tables = torrent_best.find_torrent_tables(soup)
    assert len(tables) == 1
    assert len(torrent_best.table_rows(tables[0])) == 3

    candidates = torrent_best.torrent_candidates(soup, base_url)
    assert len(candidates) == 3
    by_id = {
        torrent_best.torrent_id_from_url(candidate.url): candidate
        for candidate in candidates
    }

    # The first header spans three columns, so the td-* classes must win over
    # header indexes or every column would be shifted.
    first = by_id["241889082"]
    assert first.columns == torrent_best.UNIT3D_TORRENTS_COLUMNS
    assert first.title == "Test 2099 S01 1080p WEBRip 10Bit DDP5 1 H265-d3g"
    assert first.url == "https://example.com/torrent/241889082"
    assert first.download_url == (
        "https://example.com/download/241889082/"
        "Test.2099.S01.1080p.WEBRip.10Bit.DDP5.1.H265-d3g.torrent"
    )
    assert torrent_best.candidate_uses_direct_download(first)
    assert torrent_best.get_size_mb(first.row, first.columns) == pytest.approx(
        14.8 * 1024
    )
    assert torrent_best.get_seeders(first.row, first.columns) == 91
    assert torrent_best.get_completed(first.row, first.columns) == 195
    assert torrent_best.get_age_years(first.row, first.columns) > 0
    assert torrent_best.has_free_download(first.row)

    second = by_id["241889051"]
    assert (
        second.title
        == "Test 2099 S01 NORDiC 2160p SDR WEB-DL DDP5 1 Atmos H 265-NorTekst"
    )
    assert torrent_best.get_size_mb(second.row, second.columns) == pytest.approx(
        46.5 * 1024
    )
    assert torrent_best.get_seeders(second.row, second.columns) == 47
    assert torrent_best.get_completed(second.row, second.columns) == 116
    assert torrent_best.get_resolution_rank(second.row) == 9

    third = by_id["241888528"]
    assert torrent_best.get_size_mb(third.row, third.columns) == pytest.approx(
        13.3 * 1024
    )
    assert torrent_best.get_seeders(third.row, third.columns) == 106
    assert torrent_best.get_completed(third.row, third.columns) == 228
    assert torrent_best.get_resolution_rank(third.row) == 0.1

    best = torrent_best.best_torrent_from_soup(soup, base_url)
    assert best.url == "https://example.com/torrent/241888528"
    assert best.seeders == 106


def test_process_unit3d_browse_table_downloads_directly(monkeypatch, tmp_path):
    listing_url = "https://example.com/torrents/browse/index/query/Test%25202099"
    pages = {listing_url: read_fixture("unit3d_browse_table.html")}
    downloads = []

    def fake_fetch(args, url):
        assert url == listing_url  # the selected /torrent/ page should not be fetched
        return pages[url]

    def fake_download(args, url, output_name=None):
        downloads.append((url, output_name))
        return str(tmp_path / output_name)

    monkeypatch.setattr(torrent_best, "fetch_html", fake_fetch)
    monkeypatch.setattr(torrent_best, "download_file", fake_download)

    args = SimpleNamespace(local_html=False, select_only=False, prefix=str(tmp_path))
    state = torrent_best.RunState()
    torrent_best.process_url(args, listing_url, state)

    assert downloads == [
        (
            (
                "https://example.com/download/241888528/"
                "Test.2099.S01.720p.AMZN.WEB-DL.DDP5.1.Atmos.H.264-FLUX.torrent"
            ),
            "241888528 Test 2099 S01 720p AMZN WEB-DL DDP5 1 Atmos H 264-FLUX.torrent",
        )
    ]
    assert state.torrents_downloaded == 1
    assert state.remaining_torrent_urls == []


def test_process_unit3d_similar_list_downloads_directly(monkeypatch, tmp_path):
    listing_url = "https://example.com/torrents/similar/1.12345"
    pages = {listing_url: read_fixture("unit3d_similar_list.html")}
    downloads = []

    def fake_fetch(args, url):
        assert url == listing_url  # the selected /torrents/ page should not be fetched
        return pages[url]

    def fake_download(args, url, output_name=None):
        downloads.append((url, output_name))
        return str(tmp_path / output_name)

    monkeypatch.setattr(torrent_best, "fetch_html", fake_fetch)
    monkeypatch.setattr(torrent_best, "download_file", fake_download)

    args = SimpleNamespace(local_html=False, select_only=False, prefix=str(tmp_path))
    state = torrent_best.RunState()
    torrent_best.process_url(args, listing_url, state)

    assert downloads == [
        (
            "https://example.com/torrents/download/299267",
            "299267 REPACK2 1080p AMZN WEB-DL DD+ 5.1 Atmos H.264-CHORTLE.torrent",
        )
    ]
    assert state.torrents_downloaded == 1
    assert state.remaining_torrent_urls == []


def test_process_grouped_similar_torrents_downloads_directly(monkeypatch, tmp_path):
    listing_url = "https://example.com/movies/m-other-1999"
    pages = {listing_url: read_fixture("similar_torrents_grouped.html")}
    downloads = []

    def fake_fetch(args, url):
        assert url == listing_url  # the selected /torrents/ page should not be fetched
        return pages[url]

    def fake_download(args, url, output_name=None):
        downloads.append((url, output_name))
        return str(tmp_path / output_name)

    monkeypatch.setattr(torrent_best, "fetch_html", fake_fetch)
    monkeypatch.setattr(torrent_best, "download_file", fake_download)

    args = SimpleNamespace(local_html=False, select_only=False, prefix=str(tmp_path))
    state = torrent_best.RunState()
    torrent_best.process_url(args, listing_url, state)

    assert downloads == [
        (
            "https://example.com/torrents/download/14960",
            "14960 M-OTHER 1999 1080p Hulu WEB-DL AAC2.0 H.264-ZETA.torrent",
        )
    ]
    assert state.torrents_downloaded == 1
    assert state.remaining_torrent_urls == []


def test_direct_torrents_url_tries_reverse_download_shape(monkeypatch, tmp_path):
    downloads = []

    def fake_fetch(args, url):
        raise AssertionError("direct /torrents/ URL should not be fetched")

    def fake_download(args, url, output_name=None):
        downloads.append((url, output_name))
        if url.endswith("/29726/download"):
            raise UnrecoverableError("HTTP404: HTTPNotFound")
        return str(tmp_path / output_name)

    monkeypatch.setattr(torrent_best, "fetch_html", fake_fetch)
    monkeypatch.setattr(torrent_best, "download_file", fake_download)

    args = SimpleNamespace(local_html=False, select_only=False, prefix=str(tmp_path))
    state = torrent_best.RunState()
    torrent_best.process_url(args, "https://example.com/torrents/29726", state)

    assert downloads == [
        ("https://example.com/torrents/29726/download", "29726.torrent"),
        ("https://example.com/torrents/download/29726", "29726.torrent"),
    ]
    assert state.torrents_downloaded == 1


def test_direct_torrents_url_uses_download_link_without_fetch(monkeypatch, tmp_path):
    downloads = []

    def fake_fetch(args, url):
        raise AssertionError("direct /torrents/ URL should not be fetched")

    def fake_download(args, url, output_name=None):
        downloads.append((url, output_name))
        return str(tmp_path / output_name)

    monkeypatch.setattr(torrent_best, "fetch_html", fake_fetch)
    monkeypatch.setattr(torrent_best, "download_file", fake_download)

    args = SimpleNamespace(local_html=False, select_only=False, prefix=str(tmp_path))
    state = torrent_best.RunState()
    torrent_best.process_url(args, "https://example.com/torrents/33913", state)

    assert downloads == [
        ("https://example.com/torrents/33913/download", "33913.torrent")
    ]
    assert state.torrents_downloaded == 1


def test_filename_from_url_is_safe():
    assert (
        torrent_best.filename_from_url(
            "https://example.com/download/torrent/99.night.of.the.living.dead.1968.torrent?token=abc"
        )
        == "99.night.of.the.living.dead.1968.torrent"
    )


def test_pace_links_sleeps_between_calls(monkeypatch):
    sleeps = []
    clock = [100.0]
    monkeypatch.setattr(torrent_best.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        torrent_best.time, "sleep", lambda seconds: sleeps.append(seconds)
    )
    args = SimpleNamespace(sleep_links=3)

    torrent_best.pace_links(args)
    torrent_best.mark_link_finished(args)
    clock[0] = 101.0
    torrent_best.pace_links(args)
    torrent_best.mark_link_finished(args)

    assert sleeps == [2.0]


def test_is_stop_error_for_403_and_429():
    assert torrent_best.is_stop_error(HTTPTooManyRequestsError())
    assert torrent_best.is_stop_error(RecoverableError("HTTP403"))
    assert not torrent_best.is_stop_error(RecoverableError("HTTP404"))


def test_html_looks_blocked():
    assert torrent_best.html_looks_blocked(
        "<html><title>429 Too Many Requests</title></html>"
    )
    assert torrent_best.html_looks_blocked("<html><title>403 Forbidden</title></html>")
    assert torrent_best.html_looks_blocked("<html><title>Access Denied</title></html>")
    assert torrent_best.html_looks_blocked(
        "<html><title>Just a moment...</title></html>"
    )
    assert torrent_best.html_looks_blocked(
        """
        <!DOCTYPE html>
        <html>
            <head>
                <meta charset="UTF-8" />
                <meta name="robots" content="noindex,nofollow" />
            </head>
            <body>
                <div class="container">
                    <h1>Whoops, looks like something went wrong.</h1>
                </div>
            </body>
        </html>
        """
    )
    assert torrent_best.html_looks_blocked(
        "<html><title>Too Many Attempts.</title></html>"
    )
    assert torrent_best.html_looks_blocked(
        "<html><title>Tracker</title><body>You have reached your daily download limit.</body></html>"
    )
    assert torrent_best.html_looks_blocked(
        "<html><title>Sorry, you have been blocked</title></html>"
    )
    assert torrent_best.html_looks_blocked(
        "<html><title>Tracker</title><body>Your download limit has been exceeded.</body></html>"
    )
    assert not torrent_best.html_looks_blocked(
        "<html><title>Night of the Living Dead 1968</title></html>"
    )
    assert not torrent_best.html_looks_blocked("<html><title>Flight 429</title></html>")
    assert not torrent_best.html_looks_blocked(
        "<html><title>Forbidden Planet</title></html>"
    )
    assert not torrent_best.html_looks_blocked(
        "<html><title>Tracker</title><script>const rateLimit = 3;</script><body>Movies</body></html>"
    )


@pytest.mark.parametrize(
    "error_factory",
    [
        pytest.param(HTTPTooManyRequestsError, id="429"),
        pytest.param(lambda: RecoverableError("HTTP403"), id="403"),
    ],
)
def test_download_403_or_429_blocks_further_downloads_but_keeps_evaluating(
    monkeypatch, error_factory
):
    first_movie = "https://example.com/movie/night-of-the-living-dead-1968"
    second_movie = "https://example.com/movie/night-of-the-living-dead-1968-copy"
    second_page = read_fixture("movie_page.html").replace("71272", "99999")
    pages = {
        first_movie: read_fixture("movie_page.html"),
        second_movie: second_page,
        "https://example.com/torrent/71272-night-of-the-living-dead-1968-1080p-bluray-aac20-x264-public": read_fixture(
            "torrent_with_subtitle.html"
        ),
    }
    downloads = []

    def fake_fetch(args, url):
        return pages[url]

    def fake_download(args, url, output_name=None):
        downloads.append(url)
        raise error_factory()

    monkeypatch.setattr(torrent_best, "fetch_html", fake_fetch)
    monkeypatch.setattr(torrent_best, "download_file", fake_download)

    state = torrent_best.RunState()
    args = SimpleNamespace(local_html=False, select_only=False, prefix="/tmp")
    torrent_best.process_url(args, first_movie, state)
    torrent_best.process_url(args, second_movie, state)

    assert state.downloads_blocked is True
    assert state.remaining_torrent_urls == [
        "https://example.com/torrent/71272-night-of-the-living-dead-1968-1080p-bluray-aac20-x264-public",
        "https://example.com/torrent/99999-night-of-the-living-dead-1968-1080p-bluray-aac20-x264-public",
    ]
    assert len(downloads) == 1  # no second download attempt


@pytest.mark.parametrize(
    "error_factory",
    [
        pytest.param(HTTPTooManyRequestsError, id="429"),
        pytest.param(lambda: RecoverableError("HTTP403"), id="403"),
    ],
)
def test_fetch_403_or_429_stops_network_and_queues_direct_torrent(
    monkeypatch, error_factory
):
    args = SimpleNamespace(local_html=False, select_only=False, prefix="/tmp")
    state = torrent_best.RunState()

    def fake_fetch(args, url):
        raise error_factory()

    monkeypatch.setattr(torrent_best, "fetch_html", fake_fetch)
    torrent_best.process_url(
        args, "https://example.com/movie/night-of-the-living-dead-1968", state
    )
    assert state.network_stopped is True
    assert state.remaining_torrent_urls == []

    direct_url = "https://example.com/torrent/71272-night-of-the-living-dead-1968"
    torrent_best.process_url(args, direct_url, state)
    assert state.remaining_torrent_urls == [direct_url]


def test_save_remaining_torrents_appends_and_dedupes(tmp_path):
    first = [
        "https://example.com/torrent/1-one",
        "https://example.com/torrent/2-two",
    ]
    torrent_best.save_remaining_torrents(first, base_dir=tmp_path)
    torrent_best.save_remaining_torrents(
        first
        + ["https://example.com/torrent/3-three", "https://example.org/torrent/4-four"],
        base_dir=tmp_path,
    )

    assert (tmp_path / "example.com.list").read_text().splitlines() == [
        "https://example.com/torrent/1-one",
        "https://example.com/torrent/2-two",
        "https://example.com/torrent/3-three",
    ]
    assert (tmp_path / "example.org.list").read_text().splitlines() == [
        "https://example.org/torrent/4-four",
    ]


def test_parse_args_local_html_and_flags(monkeypatch):
    monkeypatch.setattr(
        "sys.argv",
        [
            "torrent.best",
            "--no-selenium",
            "--local-html",
            "--select-only",
            "--wait",
            "0",
            "--sleep-links",
            "0",
            "page.html",
        ],
    )
    args = torrent_best.parse_args()
    assert args.local_html is True
    assert args.selenium is False
    assert args.select_only is True
    assert args.wait == 0
    assert args.sleep_links == 0
    assert args.paths == ["page.html"]


def test_parse_args_drain_backlog_ignores_paths(monkeypatch, caplog):
    monkeypatch.setattr(
        "sys.argv",
        ["torrent.best", "--no-selenium", "--drain-backlog", "ignored.html"],
    )
    args = torrent_best.parse_args()
    assert args.drain_backlog is True
    assert "Ignoring positional paths" in caplog.text


def test_parse_args_rejects_invalid_wait(monkeypatch):
    monkeypatch.setattr("sys.argv", ["torrent.best", "--wait", "soon"])
    with pytest.raises(SystemExit):
        torrent_best.parse_args()


def test_disable_429_retry_drops_only_429():
    class Retry:
        status_forcelist: ClassVar[list[int]] = [429, 500]

        def new(self, **kwargs):
            return SimpleNamespace(**kwargs)

    adapter = SimpleNamespace(max_retries=Retry())
    session = SimpleNamespace(get_adapter=lambda prefix: adapter)
    torrent_best.disable_429_retry(session)
    assert adapter.max_retries.status_forcelist == [500]

    torrent_best.disable_429_retry(
        SimpleNamespace(get_adapter=lambda prefix: SimpleNamespace())
    )


def test_header_cells_variants():
    bare = BeautifulSoup(
        "<table><tr><td>Name</td><td>Size</td><td>Seeders</td></tr></table>",
        "html.parser",
    ).table
    assert [cell.get_text(strip=True) for cell in torrent_best.header_cells(bare)] == [
        "Name",
        "Size",
        "Seeders",
    ]

    th_only = BeautifulSoup(
        "<table><tr><th>Name</th><th>Size</th></tr></table>", "html.parser"
    ).table
    assert len(torrent_best.header_cells(th_only)) == 2

    no_header = BeautifulSoup(
        "<table><tr><td><a href='/x'>x</a></td></tr></table>", "html.parser"
    ).table
    assert torrent_best.header_cells(no_header) == []


def test_build_column_map_reads_comments_header():
    table = BeautifulSoup(
        """
        <table><thead><tr>
            <th>Name</th><th>Size</th><th>Seeders</th><th>Comments</th>
        </tr></thead></table>
        """,
        "html.parser",
    ).table
    assert torrent_best.build_column_map(table)["comments"] == 3


def test_size_and_age_missing_cells():
    row = BeautifulSoup("<tr><td>x</td></tr>", "html.parser").tr
    assert torrent_best.get_size_mb(row, {}) == 0
    assert torrent_best.get_age_years(row, {}) == 0
    assert torrent_best.age_years_from_text("2026-99-99") is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("576p", 0.2),
        ("540p", 0.8),
        ("1080p", 1.2),
        ("bdrip", 1.1),
        ("480p", 3),
        ("720i", 4),
        ("576i", 4.2),
        ("540i", 4.8),
        ("1080i", 5.2),
        ("480i", 6),
        ("dvdrip", 10),
        ("720p", 0.1),
        ("2160p", 9),
        ("4k", 9),
        ("plain", 7),
    ],
)
def test_resolution_rank_table(text, expected):
    row = BeautifulSoup(f"<tr><td>{text}</td></tr>", "html.parser").tr
    assert torrent_best.get_resolution_rank(row) == expected


def test_compare_rows_ties_and_subtitle_branch():
    tie = BeautifulSoup(
        '<tr><td><a href="/torrent/1">Title</a></td></tr>', "html.parser"
    ).tr
    assert torrent_best.compare_rows(tie, tie, {}) == 0

    seeded = make_table(
        make_row(title="with subs", seeders=2, subtitles=("gb",)),
        make_row(title="no subs", seeders=2, subtitles=()),
    ).find_all("tr")[1:]
    assert (
        torrent_best.compare_rows(seeded[0], seeded[1], torrent_best.DEFAULT_COLUMNS)
        == -1
    )
    assert (
        torrent_best.compare_rows(seeded[1], seeded[0], torrent_best.DEFAULT_COLUMNS)
        == 1
    )


def test_element_classes_and_detail_link_helpers():
    cell = BeautifulSoup('<td class="A B">x</td>', "html.parser").td
    assert torrent_best.element_classes(cell) == {"a", "b"}

    assert not torrent_best.is_torrent_detail_link(
        "https://example.com/torrents.php?action=download&id=1"
    )
    assert torrent_best.absolute_url("") is None
    assert torrent_best.absolute_url("/x", "https://example.com/a") == (
        "https://example.com/x"
    )
    assert torrent_best.absolute_url("/x") == "/x"


def test_detail_url_from_row_relative_fallbacks():
    row = BeautifulSoup(
        """
        <tr><td>
            <a href="/download/x">DL</a>
            <a href="/info/x">Info</a>
        </td></tr>
        """,
        "html.parser",
    ).tr
    assert torrent_best.detail_url_from_row(row, columns={"filename": 0}) == "/info/x"

    fallback = BeautifulSoup(
        '<tr><td><a href="/torrent/5-x">Title</a></td></tr>', "html.parser"
    ).tr
    assert torrent_best.detail_url_from_row(fallback, columns={"filename": 99}) == (
        "/torrent/5-x"
    )


def test_row_title_and_text_without_labels():
    row = BeautifulSoup(
        '<tr><td><span class="label">1080p</span> Plain Title</td></tr>',
        "html.parser",
    ).tr
    assert torrent_best.row_title(row, {"filename": 0}) == "Plain Title"
    assert (
        torrent_best.row_title(
            BeautifulSoup("<tr><td>Plain</td></tr>", "html.parser").tr
        )
        == "Plain"
    )


def test_torrent_id_and_candidate_helpers():
    assert (
        torrent_best.torrent_id_from_url("https://example.com/torrents.php?id=x")
        is None
    )
    assert (
        torrent_best.torrent_id_from_url("https://example.com/torrents.php?id=12")
        == "12"
    )

    candidate = torrent_best.TorrentCandidate(
        url="https://example.com/torrent/1",
        title="x",
        row=None,
        columns={},
        score=0,
        seeders=0,
        has_english_subtitles=False,
    )
    assert not torrent_best.candidate_uses_direct_download(candidate)


def test_action_download_filename_variants():
    details = SimpleNamespace(download_url="https://example.com/x", title="Title")
    assert (
        torrent_best.action_download_filename(details, "https://example.com/torrent/1")
        is None
    )

    details = SimpleNamespace(
        download_url="https://example.com/torrents.php?action=download&id=2",
        title="",
    )
    assert torrent_best.action_download_filename(
        details, "https://example.com/torrent/1"
    ) == ("2 torrent.torrent")

    details = SimpleNamespace(
        download_url="https://example.com/torrents.php?action=download",
        title="",
    )
    assert torrent_best.action_download_filename(details, "not a torrent") is None


def test_download_filenames_replace_slashes_with_dashes():
    candidate = torrent_best.TorrentCandidate(
        url="https://example.com/torrent/42",
        title="M/OTHER 1999 576p FRA DVD",
        row=None,
        columns={},
        score=0,
        seeders=0,
        has_english_subtitles=False,
    )
    assert (
        torrent_best.direct_download_filename(candidate)
        == "42 M-OTHER 1999 576p FRA DVD.torrent"
    )

    details = SimpleNamespace(
        download_url="https://example.com/download.php?id=7",
        title="M/OTHER 1999",
    )
    assert (
        torrent_best.query_download_filename(
            details, "https://example.com/details.php?id=7"
        )
        == "7 M-OTHER 1999.torrent"
    )


def test_download_php_filename_variants():
    details = SimpleNamespace(
        download_url="https://example.com/download.php?id=7&type=torrent",
        title="Some Torrent",
    )
    assert (
        torrent_best.download_php_filename(details, "https://example.com/details.php?id=1")
        == "7 Some Torrent.torrent"
    )

    details = SimpleNamespace(
        download_url="https://example.com/torrents.php?action=download&id=7",
        title="Some Torrent",
    )
    assert (
        torrent_best.download_php_filename(details, "https://example.com/torrent/7")
        is None
    )


def test_activity_card_fallbacks():
    html = """
    <div class="torrent_card">
        <div class="activity_info"><div>Seeders</div><div>1.5 GB</div></div>
        <a class="name" href="https://example.com/torrent/9-nine">Nine</a>
        <a class="dl" href="https://example.com/download/torrent/9.torrent">DL</a>
    </div>
    """
    soup = BeautifulSoup(html, "html.parser")
    candidates = torrent_best.activity_info_candidates(soup, "https://example.com/base")
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.url == "https://example.com/torrent/9-nine"
    assert candidate.download_url == "https://example.com/download/torrent/9.torrent"
    assert candidate.seeders == 0
    assert torrent_best.parse_size("1.5 GB") == 1.5 * 1024**3


def test_activity_without_any_anchor_is_ignored():
    soup = BeautifulSoup(
        '<div class="activity_info"><div>Seeders</div><div>1 GB</div></div>',
        "html.parser",
    )
    assert torrent_best.activity_info_candidates(soup) == []


def test_similar_row_without_name_is_ignored():
    soup = BeautifulSoup(
        '<article class="similar-torrent-row"><span>no link</span></article>',
        "html.parser",
    )
    assert torrent_best.similar_row_candidates(soup) == []


def test_best_candidates_empty_and_without_urls():
    assert torrent_best.best_from_candidates([]) is None
    soup = BeautifulSoup(
        '<html><body><div class="torrent_row">no link</div></body></html>',
        "html.parser",
    )
    assert torrent_best.best_torrent_from_soup(soup) is None


def test_is_listing_url_non_listing_path():
    assert not torrent_best.is_listing_url("https://example.com/torrents/123")


def test_details_helpers_handle_missing_cells():
    assert torrent_best.details_value(None, "Title") is None
    assert torrent_best.download_link(None, "/download/") is None
    assert torrent_best.subtitle_candidates(None) == []


def test_subtitle_candidates_skip_and_fallback_rows():
    page = torrent_page(
        """
        <tr><td>English</td></tr>
        <tr><td>French</td><td><a href="https://example.com/download/subtitle/1-fr.srt">DL</a></td></tr>
        <tr><td>English</td><td><a href="https://example.com/not-a-subtitle">DL</a></td></tr>
        <tr>
            <td><i class="fa flag-icon flag-icon-gb"></i> English</td>
            <td><a href="https://example.com/download/subtitle/4-en.srt">DL</a></td>
            <td>10 KB</td>
            <td>7</td>
            <td>3 days ago</td>
        </tr>
        """
    )
    details = torrent_best.parse_torrent_page(page)
    assert details.subtitle_url == "https://example.com/download/subtitle/4-en.srt"
    assert details.subtitle_age_years == pytest.approx(3 / 365)


def test_subtitle_candidates_upload_and_downloads_columns():
    page = BeautifulSoup(
        """
        <table>
          <tr><td><strong>Title</strong></td><td>Movie</td></tr>
          <tr><td><strong>Download</strong></td>
              <td><a href="https://example.com/download/torrent/5.torrent">DL</a></td></tr>
          <tr><td><strong>Subtitles</strong></td>
            <td><table>
              <thead><tr><th>Language</th><th>Download</th><th>Size</th><th>Downloads</th></tr></thead>
              <tbody>
                <tr><td>English</td>
                    <td><a href="https://example.com/download/subtitle/5-en.srt">DL</a></td>
                    <td>2 days ago</td><td>42</td></tr>
                <tr><td>English</td>
                    <td><a href="https://example.com/download/subtitle/6-en.srt">DL</a></td>
                    <td>no age</td><td>1</td></tr>
              </tbody>
            </table></td></tr>
        </table>
        """,
        "html.parser",
    )
    details = torrent_best.parse_torrent_page(page)
    assert details.subtitle_url == "https://example.com/download/subtitle/5-en.srt"
    assert details.subtitle_age_years == pytest.approx(2 / 365)


def test_action_download_url_variants():
    assert (
        torrent_best.action_download_url(BeautifulSoup("<p>x</p>", "html.parser"))
        is None
    )

    soup = BeautifulSoup(
        """
        <a href="torrents.php?action=download&id=1">one</a>
        <a href="torrents.php?action=download&id=2">two</a>
        """,
        "html.parser",
    )
    assert torrent_best.action_download_url(soup) == "torrents.php?action=download&id=1"


def test_parse_torrent_page_link_outside_download_row():
    soup = BeautifulSoup(
        """
        <html><body>
          <h1>Fallback Title</h1>
          <table><tr><td><strong>Title</strong></td><td>Table Title</td></tr></table>
          <a href="https://example.com/download/torrent/77.torrent">DL</a>
        </body></html>
        """,
        "html.parser",
    )
    details = torrent_best.parse_torrent_page(soup, "https://example.com")
    assert details.download_url == "https://example.com/download/torrent/77.torrent"


def test_is_stop_error_response_status_and_empty_html():
    class WithResponse(Exception):
        response = SimpleNamespace(status_code=403)

    assert torrent_best.is_stop_error(WithResponse())
    assert not torrent_best.html_looks_blocked("")
    assert torrent_best.state_blocked(torrent_best.RunState(downloads_blocked=True))
    assert not torrent_best.state_blocked(torrent_best.RunState())


def test_torrent_list_helpers(tmp_path):
    assert torrent_best.torrent_list_files(tmp_path) == []
    (tmp_path / "a.list").write_text("x\n")
    (tmp_path / "b.list").write_text("x\n")
    assert [path.name for path in torrent_best.torrent_list_files(tmp_path)] == [
        "a.list",
        "b.list",
    ]
    assert torrent_best.read_torrent_list(tmp_path / "absent.list") == []

    path = tmp_path / "a.list"
    torrent_best.save_torrent_list(path, ["one", "two"])
    assert path.read_text() == "one\ntwo\n"
    assert torrent_best.read_torrent_list(path) == ["one", "two"]
    torrent_best.save_torrent_list(path, [])
    assert not path.exists()
    torrent_best.save_torrent_list(path, [])

    assert torrent_best.torrent_list_path("https://host/repo/x", tmp_path) == (
        tmp_path / "host.list"
    )
    assert (
        torrent_best.torrent_list_path("/local", tmp_path) == tmp_path / "unknown.list"
    )


def test_process_torrent_lists_handles_files(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(torrent_best, "TORRENT_LIST_ROOT", tmp_path)
    empty = tmp_path / "empty.example.list"
    empty.write_text("\n")
    remaining = tmp_path / "host.example.list"
    remaining.write_text("https://host/torrent/1-one\nhttps://host/torrent/2-two\n")

    processed = []

    def process(args, url, state):
        processed.append(url)
        if url.endswith("1-one"):
            state.torrents_downloaded += 1
            return True
        state.network_stopped = True
        return False

    monkeypatch.setattr(torrent_best, "process_url", process)
    state = torrent_best.RunState()
    torrent_best.process_torrent_lists(SimpleNamespace(), state)
    assert processed == [
        "https://host/torrent/1-one",
        "https://host/torrent/2-two",
    ]
    assert state.torrents_downloaded == 1
    assert not empty.exists()
    assert torrent_best.read_torrent_list(remaining) == ["https://host/torrent/2-two"]
    assert "HTTP 429/403 on this domain" in caplog.text

    monkeypatch.setattr(torrent_best, "TORRENT_LIST_ROOT", tmp_path / "none")
    torrent_best.process_torrent_lists(SimpleNamespace(), state)
    assert "No .list files found" in caplog.text


def test_save_remaining_torrents_no_new_links_and_missing_newline(tmp_path):
    path = tmp_path / "example.com.list"
    path.write_text("https://example.com/torrent/1-one")
    written = torrent_best.save_remaining_torrents(
        ["https://example.com/torrent/1-one", "https://example.com/torrent/2-two"],
        base_dir=tmp_path,
    )
    assert written == [path]
    assert path.read_text() == (
        "https://example.com/torrent/1-one\nhttps://example.com/torrent/2-two\n"
    )
    assert (
        torrent_best.save_remaining_torrents(
            ["https://example.com/torrent/1-one"], base_dir=tmp_path
        )
        == []
    )


def test_wait_falls_back_to_lone_download_link_node():
    soup = BeautifulSoup(
        """
        <html><body>
          <a href="/download.php?id=42"><i class="fa-solid fa-download"></i></a>
        </body></html>
        """,
        "html.parser",
    )
    assert torrent_best.backup_download_url(
        soup, "https://example.com/details.php?id=42"
    ) == "https://example.com/download.php?id=42"


def test_backup_download_url_ignores_navigation_download_icon():
    page = BeautifulSoup(
        """
        <nav>
          <a href="https://example.com/profile/me/history">
            <i class="fa fa-download"></i> Torrent History
          </a>
        </nav>
        <div class="related-torrents"><i class="fa fa-spinner fa-spin"></i></div>
        """,
        "html.parser",
    )
    assert torrent_best.backup_download_url(page, "https://example.com/tv/1-show") is None


def test_selenium_content_selector_ignores_navigation_icon():
    page = BeautifulSoup(
        """
        <nav>
          <a href="https://example.com/profile/me/history">
            <i class="fa fa-download"></i> Torrent History
          </a>
        </nav>
        <div class="related-torrents"></div>
        """,
        "html.parser",
    )
    assert page.select(torrent_best.SELENIUM_CONTENT_SELECTOR) == []

    populated = BeautifulSoup(
        '<div class="torrent-file"><a class="torrent-filename" href="/torrent/1">x</a></div>',
        "html.parser",
    )
    assert populated.select(torrent_best.SELENIUM_CONTENT_SELECTOR)


@pytest.mark.parametrize("subtitle_extension", ["zip", "rar", "srt"])
def test_category_page_loads_torrent_page_for_subtitles(
    monkeypatch, tmp_path, subtitle_extension
):
    category_url = "https://example.com/tv/4906-show"
    category_html = """
    <div class="related-torrents">
      <table class="table table-condensed table-striped table-bordered">
        <thead>
          <tr>
            <th class="torrents-icon"></th>
            <th class="torrents-filename">File</th>
            <th><i class="fa fa-download"></i></th>
            <th>Age</th><th>Size</th><th>S</th><th>L</th><th>C</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td><i class="fa fa-tv torrent-icon"></i></td>
            <td><div class="torrent-file">
              <a class="torrent-filename" href="https://example.com/torrent/111-old">Old 720p</a>
            </div></td>
            <td><a class="torrent-download-icon" href="https://example.com/download/torrent/111.old.torrent"></a></td>
            <td>5 years</td><td>10 GB</td><td>2</td><td>0</td><td>1</td>
          </tr>
          <tr>
            <td><i class="fa fa-tv torrent-icon"></i></td>
            <td><div class="torrent-file">
              <a class="torrent-filename" href="https://example.com/torrent/222-best">Best 1080p</a>
              <i class="fa fa-star text-gold" title="Free Download"></i>
              <a href="https://example.com/torrents?subtitle[]=45"><i class="fa flag-icon flag-icon-gb"></i></a>
            </div></td>
            <td><a class="torrent-download-icon" href="https://example.com/download/torrent/222.best.torrent"></a></td>
            <td>1 day</td><td>1 GB</td><td>2</td><td>0</td><td>500</td>
          </tr>
        </tbody>
      </table>
    </div>
    """
    detail_url = "https://example.com/torrent/222-best"
    subtitle_url = (
        f"https://example.com/download/subtitle/999-best-english.{subtitle_extension}"
    )
    detail_html = f"""
    <table>
      <tr><td><strong>Title</strong></td><td>Best 1080p</td></tr>
      <tr><td><strong>Download</strong></td>
        <td><a href="https://example.com/download/torrent/222.best.torrent">Download</a></td>
      </tr>
      <tr><td><strong>Subtitles</strong></td>
        <td><table>
          <thead><tr><th>Language</th><th>Download</th><th>Size</th><th>Downloads</th><th>Uploaded</th></tr></thead>
          <tbody><tr>
            <td><i class="fa flag-icon flag-icon-gb"></i> English</td>
            <td><a href="{subtitle_url}">Download</a></td>
            <td>10 KB</td><td>1</td><td>1 day ago</td>
          </tr></tbody>
        </table></td>
      </tr>
    </table>
    """
    pages = {category_url: category_html, detail_url: detail_html}
    fetched = []
    downloads = []

    def fake_fetch(args, url):
        fetched.append(url)
        return pages[url]

    def fake_download(args, url, output_name=None):
        downloads.append((url, output_name))
        return str(tmp_path / (output_name or torrent_best.filename_from_url(url)))

    monkeypatch.setattr(torrent_best, "fetch_html", fake_fetch)
    monkeypatch.setattr(torrent_best, "download_file", fake_download)

    state = torrent_best.RunState()
    args = SimpleNamespace(local_html=False, select_only=False, prefix=str(tmp_path))
    assert torrent_best.process_url(args, category_url, state)

    assert fetched == [category_url, detail_url]
    assert downloads == [
        ("https://example.com/download/torrent/222.best.torrent", None),
        (subtitle_url, None),
    ]
    assert state.torrents_downloaded == 1
    assert state.remaining_torrent_urls == []


def test_download_torrent_link_is_not_direct():
    soup = BeautifulSoup(
        """
        <table>
          <tbody><tr>
            <td><div class="torrent-file">
              <a class="torrent-filename" href="https://example.com/torrent/222-best">Best</a>
            </div></td>
            <td><a class="torrent-download-icon" href="https://example.com/download/torrent/222.best.torrent"></a></td>
            <td>1 day</td><td>1 GB</td><td>2</td><td>0</td><td>1</td><td></td>
          </tr></tbody>
        </table>
        """,
        "html.parser",
    )
    candidate = torrent_best.best_torrent_from_soup(soup)
    assert candidate.url == "https://example.com/torrent/222-best"
    assert not torrent_best.candidate_uses_direct_download(candidate)


def test_wait_for_selenium_content_tolerates_content_timeout():
    torrent_best.wait_for_selenium_content(SimpleNamespace(wait=0, driver=None))

    class Driver:
        def find_elements(self, by, selector):
            return []

    torrent_best.wait_for_selenium_content(SimpleNamespace(wait=0.01, driver=Driver()))


def test_wait_for_selenium_content_surfaces_driver_failure():
    from selenium.common.exceptions import WebDriverException

    class Driver:
        def find_elements(self, by, selector):
            raise WebDriverException("browser disconnected")

    with pytest.raises(WebDriverException, match="browser disconnected"):
        torrent_best.wait_for_selenium_content(
            SimpleNamespace(wait=1, driver=Driver())
        )


def test_fetch_html_local_and_blocked(tmp_path, monkeypatch):
    local = tmp_path / "page.html"
    local.write_text("<html>Game</html>")
    assert (
        torrent_best.fetch_html(SimpleNamespace(local_html=True), str(local))
        == "<html>Game</html>"
    )

    selected = tmp_path / "torrent.html"
    selected.write_text("<html>Selected</html>")
    args = SimpleNamespace(local_html=True, torrent_html=str(selected))
    assert torrent_best.fetch_html(args, "https://host/torrent/1") == (
        "<html>Selected</html>"
    )

    with pytest.raises(FileNotFoundError, match="use --torrent-html"):
        torrent_best.fetch_html(
            SimpleNamespace(local_html=True, torrent_html=None),
            "https://host/torrent/1",
        )
    with pytest.raises(FileNotFoundError, match="Local HTML file not found"):
        torrent_best.fetch_html(
            SimpleNamespace(local_html=True), str(tmp_path / "absent.html")
        )

    blocked = SimpleNamespace(text="<title>Access Denied</title>")
    monkeypatch.setattr(torrent_best.web, "get", lambda args, url: blocked)
    with pytest.raises(HTTPTooManyRequestsError):
        torrent_best.fetch_html(SimpleNamespace(), "https://host/page")


def test_fetch_html_requests_and_selenium(monkeypatch):
    finished = []
    monkeypatch.setattr(torrent_best, "pace_links", lambda args: None)
    monkeypatch.setattr(
        torrent_best, "mark_link_finished", lambda args: finished.append(True)
    )
    monkeypatch.setattr(
        torrent_best.web,
        "get",
        lambda args, url: SimpleNamespace(text="<html>ok</html>"),
    )
    assert torrent_best.fetch_html(SimpleNamespace(), "https://host/page") == (
        "<html>ok</html>"
    )

    monkeypatch.setattr(torrent_best.web, "selenium_get_page", lambda args, url: None)
    monkeypatch.setattr(torrent_best, "wait_for_selenium_content", lambda args: None)
    driver = SimpleNamespace(page_source="<html>selenium</html>")
    assert (
        torrent_best.fetch_html(
            SimpleNamespace(selenium=True, driver=driver), "https://host/page"
        )
        == "<html>selenium</html>"
    )
    assert finished == [True, True]


def test_download_file_uses_prefix(monkeypatch, tmp_path):
    called = []
    monkeypatch.setattr(
        torrent_best.web,
        "download_url",
        lambda args, url, path: called.append((url, path)) or path,
    )
    args = SimpleNamespace(prefix=str(tmp_path))
    result = torrent_best.download_file(
        args, "https://host/download/torrent/1.torrent", output_name="1.torrent"
    )
    assert result == str(tmp_path / "1.torrent")
    assert called == [
        ("https://host/download/torrent/1.torrent", str(tmp_path / "1.torrent"))
    ]


def test_download_file_rejects_html_block_page(monkeypatch, tmp_path):
    def fake_download(args, url, path):
        Path(path).write_text(
            "<!DOCTYPE html><html><body><h1>Whoops, looks like something went wrong.</h1></body></html>",
            encoding="utf-8",
        )
        return path

    monkeypatch.setattr(torrent_best.web, "download_url", fake_download)
    args = SimpleNamespace(prefix=str(tmp_path))
    with pytest.raises(HTTPTooManyRequestsError):
        torrent_best.download_file(
            args,
            "https://host/download/torrent/1.torrent",
            output_name="1.torrent",
        )
    assert not (tmp_path / "1.torrent").exists()


@pytest.mark.parametrize(
    "html",
    [
        "<!DOCTYPE html><html><body>Please log in</body></html>",
        "<html><body>Generic error page</body></html>",
        '{"message": "Too Many Attempts."}',
    ],
)
def test_download_file_rejects_non_block_html_or_json(monkeypatch, tmp_path, html):
    def fake_download(args, url, path):
        Path(path).write_text(html, encoding="utf-8")
        return path

    monkeypatch.setattr(torrent_best.web, "download_url", fake_download)
    args = SimpleNamespace(prefix=str(tmp_path))
    with pytest.raises(HTTPTooManyRequestsError):
        torrent_best.download_file(
            args,
            "https://host/download/torrent/1.torrent",
            output_name="1.torrent",
        )
    assert not (tmp_path / "1.torrent").exists()


def test_download_file_rejects_non_torrent_file(monkeypatch, tmp_path):
    def fake_download(args, url, path):
        Path(path).write_bytes(b"not a torrent")
        return path

    monkeypatch.setattr(torrent_best.web, "download_url", fake_download)
    args = SimpleNamespace(prefix=str(tmp_path))
    with pytest.raises(HTTPTooManyRequestsError, match="not a bencoded torrent"):
        torrent_best.download_file(
            args,
            "https://host/download/torrent/1.torrent",
            output_name="1.torrent",
        )
    assert not (tmp_path / "1.torrent").exists()


def test_download_file_keeps_torrent(monkeypatch, tmp_path):
    torrent = b"d4:infod4:name1:xee"

    def fake_download(args, url, path):
        Path(path).write_bytes(torrent)
        return path

    monkeypatch.setattr(torrent_best.web, "download_url", fake_download)
    args = SimpleNamespace(prefix=str(tmp_path))
    result = torrent_best.download_file(
        args,
        "https://host/download/torrent/1.torrent",
        output_name="1.torrent",
    )
    assert result == str(tmp_path / "1.torrent")
    assert (tmp_path / "1.torrent").read_bytes() == torrent


def test_download_file_keeps_subtitle(monkeypatch, tmp_path):
    subtitle = b"1\n00:00:01,000 --> 00:00:02,000\nHello\n"

    def fake_download(args, url, path):
        Path(path).write_bytes(subtitle)
        return path

    monkeypatch.setattr(torrent_best.web, "download_url", fake_download)
    args = SimpleNamespace(prefix=str(tmp_path))
    result = torrent_best.download_file(
        args,
        "https://host/download/subtitle/1.srt",
        output_name="1.srt",
    )
    assert result == str(tmp_path / "1.srt")
    assert (tmp_path / "1.srt").read_bytes() == subtitle


def test_download_selected_without_download_url(caplog):
    state = torrent_best.RunState()
    details = torrent_best.TorrentPage("x", None, None, None, False)
    assert not torrent_best.download_selected(
        SimpleNamespace(), "https://host/torrent/1", details, state
    )
    assert "Could not find a download link" in caplog.text


def test_download_selected_subtitle_stop_error(monkeypatch, caplog):
    def download(args, url, output_name=None):
        if "subtitle" in url:
            raise HTTPTooManyRequestsError()
        return "/tmp/1.torrent"

    monkeypatch.setattr(torrent_best, "download_file", download)
    details = torrent_best.TorrentPage(
        "x",
        "https://host/download/torrent/1.torrent",
        "https://host/download/subtitle/1.srt",
        1.0,
        True,
    )
    state = torrent_best.RunState()
    assert torrent_best.download_selected(
        SimpleNamespace(), "https://host/torrent/1", details, state
    )
    assert state.downloads_blocked
    assert state.remaining_torrent_urls == ["https://host/torrent/1"]
    assert state.torrents_downloaded == 1
    assert "while downloading the subtitle" in caplog.text


def test_download_selected_subtitle_raises_other_errors(monkeypatch):
    def download(args, url, output_name=None):
        raise RuntimeError("disk full")

    monkeypatch.setattr(torrent_best, "download_file", download)
    details = torrent_best.TorrentPage(
        "x",
        "https://host/download/torrent/1.torrent",
        "https://host/download/subtitle/1.srt",
        1.0,
        True,
    )
    with pytest.raises(RuntimeError):
        torrent_best.download_selected(
            SimpleNamespace(),
            "https://host/torrent/1",
            details,
            torrent_best.RunState(),
        )


def test_direct_torrents_fallback_errors(monkeypatch):
    def raises_non_404(args, url, output_name=None):
        raise UnrecoverableError("HTTP500")

    monkeypatch.setattr(torrent_best, "download_file", raises_non_404)
    with pytest.raises(UnrecoverableError):
        torrent_best.download_direct_torrents(
            SimpleNamespace(), "https://host/torrents/1", torrent_best.RunState()
        )

    def always_404(args, url, output_name=None):
        raise UnrecoverableError("HTTP404")

    monkeypatch.setattr(torrent_best, "download_file", always_404)
    assert not torrent_best.download_direct_torrents(
        SimpleNamespace(), "https://host/torrents/1", torrent_best.RunState()
    )


def test_process_url_stopped_and_torrents_modes(monkeypatch, capsys):
    state = torrent_best.RunState(network_stopped=True)
    assert not torrent_best.process_url(
        SimpleNamespace(local_html=False), "https://host/page", state
    )

    url = "https://host/torrents/1"
    assert torrent_best.process_url(
        SimpleNamespace(local_html=False, select_only=True), url
    )
    assert capsys.readouterr().out.strip() == url

    blocked = torrent_best.RunState(downloads_blocked=True)
    assert not torrent_best.process_url(
        SimpleNamespace(local_html=False, select_only=False), url, blocked
    )
    assert blocked.remaining_torrent_urls == [url]


def test_process_url_non_stop_fetch_error(monkeypatch):
    def broken(args, url):
        raise RuntimeError("boom")

    monkeypatch.setattr(torrent_best, "fetch_html", broken)
    with pytest.raises(RuntimeError):
        torrent_best.process_url(
            SimpleNamespace(local_html=False), "https://host/movie/x"
        )


def test_process_url_empty_html(monkeypatch):
    monkeypatch.setattr(torrent_best, "fetch_html", lambda args, url: "")
    assert not torrent_best.process_url(
        SimpleNamespace(local_html=False), "https://host/movie/x"
    )


def test_process_url_detail_select_only_and_blocked(monkeypatch, capsys):
    detail = "https://host/torrent/1-one"
    monkeypatch.setattr(
        torrent_best,
        "fetch_html",
        lambda args, url: (
            '<html><body><a href="torrents.php?action=download&id=1">DL</a></body></html>'
        ),
    )
    assert torrent_best.process_url(
        SimpleNamespace(local_html=False, select_only=True), detail
    )
    assert capsys.readouterr().out.strip() == detail

    state = torrent_best.RunState(downloads_blocked=True)
    assert not torrent_best.process_url(
        SimpleNamespace(local_html=False, select_only=False), detail, state
    )
    assert state.remaining_torrent_urls == [detail]


def test_process_url_no_candidate_branches(monkeypatch, caplog):
    horror_html = """
    <table><thead><tr><th>Name</th><th>Size</th><th>Seeders</th></tr></thead>
    <tbody><tr class="torrent_row">
      <td><a href="https://host/torrent/1">One</a>
          <a href="https://host/taglist=horror">horror</a></td>
      <td>1 GB</td><td>1</td>
    </tr></tbody></table>
    """
    monkeypatch.setattr(torrent_best, "fetch_html", lambda args, url: horror_html)
    state = torrent_best.RunState()
    assert torrent_best.process_url(
        SimpleNamespace(local_html=False), "https://host/movie/x", state
    )
    assert "Skipped 1 horror torrent" in caplog.text

    rows_without_links = """
    <table><thead><tr><th>Name</th><th>Size</th><th>Seeders</th></tr></thead>
    <tbody><tr class="torrent_row"><td>One</td><td>1 GB</td><td>1</td></tr></tbody></table>
    """
    monkeypatch.setattr(
        torrent_best, "fetch_html", lambda args, url: rows_without_links
    )
    assert not torrent_best.process_url(
        SimpleNamespace(local_html=False), "https://host/movie/x"
    )
    assert "none had a usable detail link" in caplog.text

    monkeypatch.setattr(torrent_best, "fetch_html", lambda args, url: "<html></html>")
    assert not torrent_best.process_url(
        SimpleNamespace(local_html=False), "https://host/movie/x"
    )
    assert "Could not find any torrent rows" in caplog.text


def test_backup_download_url_finds_single_icon_or_download_php_link():
    icon_and_php = BeautifulSoup(
        """
        <html><body>
          <h1>Movie</h1>
          <a href="/download.php?id=42"><i class="fa-solid fa-download"></i></a>
        </body></html>
        """,
        "html.parser",
    )
    assert torrent_best.backup_download_url(
        icon_and_php, "https://example.com/details.php?id=42"
    ) == "https://example.com/download.php?id=42"

    plain_icon = BeautifulSoup(
        '<html><body><a href="/torrents/download/7"><i class="fa fa-download"></i></a></body></html>',
        "html.parser",
    )
    assert torrent_best.backup_download_url(
        plain_icon, "https://example.com/torrents/7"
    ) == "https://example.com/torrents/download/7"


def test_backup_download_url_requires_exactly_one_link():
    ambiguous = BeautifulSoup(
        """
        <a href="/download.php?id=1"><i class="fa-solid fa-download"></i></a>
        <a href="/download.php?id=2"><i class="fa-solid fa-download"></i></a>
        """,
        "html.parser",
    )
    assert (
        torrent_best.backup_download_url(
            ambiguous, "https://example.com/details.php?id=1"
        )
        is None
    )

    duplicate = BeautifulSoup(
        """
        <a href="/download.php?id=1"><i class="fa-solid fa-download"></i></a>
        <a href="/download.php?id=1"><span class="label">Download</span></a>
        """,
        "html.parser",
    )
    assert torrent_best.backup_download_url(
        duplicate, "https://example.com/details.php?id=1"
    ) == ("https://example.com/download.php?id=1")

    assert (
        torrent_best.backup_download_url(
            BeautifulSoup("<html><body><p>nothing</p></body></html>", "html.parser"),
            "https://example.com/details.php?id=1",
        )
        is None
    )


def test_process_url_falls_back_to_lone_download_link(monkeypatch, tmp_path, caplog):
    page_url = "https://example.com/movie/night-of-the-living-dead-1968"
    page = """
    <html><body>
      <h1>Night of the Living Dead 1968</h1>
      <a href="/download.php?id=42&amp;type=torrent"><i class="fa-solid fa-download"></i></a>
    </body></html>
    """
    downloads = []

    monkeypatch.setattr(torrent_best, "fetch_html", lambda args, url: page)

    def fake_download(args, url, output_name=None):
        downloads.append((url, output_name))
        return str(tmp_path / output_name)

    monkeypatch.setattr(torrent_best, "download_file", fake_download)

    state = torrent_best.RunState()
    assert torrent_best.process_url(
        SimpleNamespace(local_html=False, select_only=False, prefix=str(tmp_path)),
        page_url,
        state,
    )

    assert downloads == [
        (
            "https://example.com/download.php?id=42&type=torrent",
            "42 Night of the Living Dead 1968.torrent",
        )
    ]
    assert state.torrents_downloaded == 1


def test_process_url_does_not_guess_between_backup_links(monkeypatch, caplog):
    page = """
    <html><body>
      <a href="/download.php?id=1"><i class="fa-solid fa-download"></i></a>
      <a href="/download.php?id=2"><i class="fa-solid fa-download"></i></a>
    </body></html>
    """
    monkeypatch.setattr(torrent_best, "fetch_html", lambda args, url: page)

    assert not torrent_best.process_url(
        SimpleNamespace(local_html=False, select_only=False),
        "https://example.com/movie/x",
        torrent_best.RunState(),
    )
    assert "Could not find any torrent rows" in caplog.text


def test_process_url_candidate_select_only_and_blocked(monkeypatch, capsys):
    page = read_fixture("movie_page.html")
    monkeypatch.setattr(torrent_best, "fetch_html", lambda args, url: page)
    listing = "https://host/movie/night-of-the-living-dead-1968"
    assert torrent_best.process_url(
        SimpleNamespace(local_html=False, select_only=True), listing
    )
    selected = "https://example.com/torrent/71272-night-of-the-living-dead-1968-1080p-bluray-aac20-x264-public"
    assert capsys.readouterr().out.strip() == selected

    state = torrent_best.RunState(downloads_blocked=True)
    assert not torrent_best.process_url(
        SimpleNamespace(local_html=False, select_only=False), listing, state
    )
    assert state.remaining_torrent_urls == [selected]


def test_process_url_nested_torrent_fetch_errors(monkeypatch):
    detail = "https://example.com/torrent/71272-night-of-the-living-dead-1968-1080p-bluray-aac20-x264-public"
    listing = "https://host/movie/night-of-the-living-dead-1968"
    page = read_fixture("movie_page.html")
    calls = []

    def fetch(args, url):
        calls.append(url)
        if url == listing:
            return page
        raise HTTPTooManyRequestsError()

    monkeypatch.setattr(torrent_best, "fetch_html", fetch)
    state = torrent_best.RunState()
    assert not torrent_best.process_url(
        SimpleNamespace(local_html=False), listing, state
    )
    assert state.remaining_torrent_urls == [detail]
    assert state.network_stopped

    def broken(args, url):
        if url == listing:
            return page
        raise RuntimeError("boom")

    monkeypatch.setattr(torrent_best, "fetch_html", broken)
    with pytest.raises(RuntimeError):
        torrent_best.process_url(SimpleNamespace(local_html=False), listing)

    def empty(args, url):
        return page if url == listing else ""

    monkeypatch.setattr(torrent_best, "fetch_html", empty)
    assert not torrent_best.process_url(
        SimpleNamespace(local_html=False), listing, torrent_best.RunState()
    )


def test_main_processes_paths_and_saves_remaining(monkeypatch, capsys, tmp_path):
    args = SimpleNamespace(drain_backlog=False, selenium=False)
    monkeypatch.setattr(torrent_best, "parse_args", lambda: args)
    monkeypatch.setattr(torrent_best, "TORRENT_LIST_ROOT", tmp_path)
    monkeypatch.setattr(
        torrent_best.shell_utils, "gen_paths", lambda args: ["https://host/movie/x"]
    )

    def process(args, url, state):
        state.remaining_torrent_urls.append(url)
        state.torrents_downloaded += 1

    monkeypatch.setattr(torrent_best, "process_url", process)

    assert torrent_best.main() is None
    assert (tmp_path / "host.list").read_text().splitlines() == [
        "https://host/movie/x"
    ]
    assert "Total .torrent files downloaded: 1" in capsys.readouterr().err


def test_main_drain_backlog_and_selenium_shutdown(
    monkeypatch, capsys, caplog, tmp_path
):
    class FakeDriver:
        def __init__(self):
            self.quits = 0

        def quit(self):
            self.quits += 1

    driver = FakeDriver()
    args = SimpleNamespace(
        drain_backlog=True, selenium=True, driver=driver, verbose=0, manual=True
    )
    monkeypatch.setattr(torrent_best, "parse_args", lambda: args)
    monkeypatch.setattr(torrent_best, "TORRENT_LIST_ROOT", tmp_path)

    assert torrent_best.main() is None
    assert "No .list files found" in caplog.text
    assert "Total .torrent files downloaded: 0" in capsys.readouterr().err
    assert driver.quits == 1

def write_local_torrent(path, *, length=None, files=None, name="Big.Buck.Bunny.mkv"):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    name_bytes = name.encode()
    if files is not None:
        file_entries = b"".join(
            b"d6:lengthi"
            + str(size).encode()
            + b"e4:pathl"
            + str(len(str(index))).encode()
            + b":"
            + str(index).encode()
            + b"ee"
            for index, size in enumerate(files)
        )
        info = b"d5:filesl" + file_entries + b"e4:name" + str(len(name_bytes)).encode() + b":" + name_bytes + b"e"
    else:
        info = (
            b"d6:lengthi"
            + str(length).encode()
            + b"e4:name"
            + str(len(name_bytes)).encode()
            + b":"
            + name_bytes
            + b"e"
        )
    path.write_bytes(b"d4:info" + info + b"e")
    return path


def test_process_local_torrents_moves_best_resolution_match_and_trashes_others(tmp_path, monkeypatch):
    source = tmp_path / "source"
    destination = tmp_path / "downloads"
    low_res = write_local_torrent(
        source / "Big.Buck.Bunny.2008.576p.BDRip.AAC.1.0.x264-GROUP.torrent",
        length=1_296_894_254,
    )
    high_res = write_local_torrent(
        source / "Big.Buck.Bunny.2008.1080p.WEB-DL.AAC.2.0.H.264-GROUP.torrent",
        length=4_114_745_238,
    )
    trashed = []
    monkeypatch.setattr(
        torrent_best.shell_utils,
        "trash",
        lambda args, path: (trashed.append(Path(path)), Path(path).unlink()),
    )
    args = SimpleNamespace(
        prefix=str(destination),
        simulate=False,
        dry_run=False,
        override_trash="trash",
    )
    state = torrent_best.RunState()

    assert torrent_best.process_local_torrents(args, [low_res, high_res], state) is True

    assert (destination / low_res.name).is_file()
    assert not low_res.exists()
    assert trashed == [high_res]
    assert not high_res.exists()
    assert state.torrents_downloaded == 1


def test_process_local_torrents_uses_metadata_total_size_for_multi_file_torrents(
    tmp_path, monkeypatch
):
    source = tmp_path / "source"
    destination = tmp_path / "downloads"
    small = write_local_torrent(source / "Sintel.2010.720p.WEB-DL.torrent", length=512 * 1024**2)
    large = write_local_torrent(
        source / "Sintel.2010.720p.BluRay.torrent",
        files=[1536 * 1024**2, 2560 * 1024**2],
        name="Sintel.2010.720p.BluRay",
    )
    trashed = []
    monkeypatch.setattr(
        torrent_best.shell_utils,
        "trash",
        lambda args, path: (trashed.append(Path(path)), Path(path).unlink()),
    )
    args = SimpleNamespace(
        prefix=str(destination),
        simulate=False,
        dry_run=False,
        override_trash="trash",
    )

    assert torrent_best.process_local_torrents(
        args, [large, small], torrent_best.RunState()
    )

    assert (destination / small.name).is_file()
    assert trashed == [large]
    assert not large.exists()


@pytest.mark.parametrize(
    ("simulate", "dry_run"),
    [(True, True), (False, True), (True, False)],
)
def test_process_local_torrents_dry_run_changes_nothing(
    tmp_path, monkeypatch, capsys, caplog, simulate, dry_run
):
    source = tmp_path / "source"
    destination = tmp_path / "downloads"
    first = write_local_torrent(source / "Tears.of.Steel.2012.576p.BDRip.torrent", length=1024**3)
    second = write_local_torrent(source / "Tears.of.Steel.2012.1080p.WEB-DL.torrent", length=1024**3)

    def fail_trash(args, path):
        raise AssertionError("dry run must not trash files")

    monkeypatch.setattr(torrent_best.shell_utils, "trash", fail_trash)
    caplog.set_level(logging.INFO, logger="library")
    args = SimpleNamespace(
        prefix=str(destination),
        simulate=simulate,
        dry_run=dry_run,
        override_trash="trash",
    )
    state = torrent_best.RunState()

    assert torrent_best.process_local_torrents(args, [first, second], state)

    output = capsys.readouterr().out
    assert "dry run: would move" in output
    assert first.name in output
    assert "dry run: would delete" in output
    assert second.name in output
    assert first.is_file() and second.is_file()
    assert not destination.exists()
    assert state.torrents_downloaded == 0
    assert "would move" in caplog.text
    assert "would delete" in caplog.text


def test_parse_args_accepts_dry_run(monkeypatch):
    monkeypatch.setattr(
        "sys.argv",
        ["torrent.best", "--no-selenium", "--dry-run"],
    )

    args = torrent_best.parse_args()

    assert args.simulate is True
    assert args.dry_run is True


def test_main_recursively_finds_local_torrents_in_directories(
    tmp_path, monkeypatch, capsys
):
    source = tmp_path / "example-tracker" / "torrents" / "download"
    destination = tmp_path / "Downloads"
    best = write_local_torrent(
        source / "nested" / "Tears.of.Steel.2012.576p.BDRip.torrent",
        length=1024**3,
    )
    other = write_local_torrent(
        source / "deeper" / "nested" / "Tears.of.Steel.2012.1080p.WEB-DL.torrent",
        length=2 * 1024**3,
    )
    unrelated = source / "notes.txt"
    unrelated.write_text("keep me")

    trashed = []
    monkeypatch.setattr(
        torrent_best.shell_utils,
        "trash",
        lambda args, path: (trashed.append(Path(path)), Path(path).unlink()),
    )
    args = SimpleNamespace(
        paths=[str(source)],
        from_json=False,
        drain_backlog=False,
        selenium=False,
        local_html=False,
        select_only=False,
        prefix=str(destination),
        simulate=False,
        dry_run=False,
        override_trash="trash",
    )
    monkeypatch.setattr(torrent_best, "parse_args", lambda: args)

    assert torrent_best.main() is None

    assert (destination / best.name).is_file()
    assert not best.exists()
    assert trashed == [other]
    assert not other.exists()
    assert unrelated.read_text() == "keep me"
    assert str(destination / best.name) in capsys.readouterr().out

def test_process_local_torrents_handles_multiple_groups_at_once(tmp_path, monkeypatch):
    source = tmp_path / "source"
    destination = tmp_path / "downloads"
    movie_a_best = write_local_torrent(
        source / "Big.Buck.Bunny.2008.REMASTERED.576p.BDRip.torrent",
        length=1024**3,
    )
    movie_a_other = write_local_torrent(
        source / "Big.Buck.Bunny.2008.EXTENDED.1080p.WEB-DL.torrent",
        length=2 * 1024**3,
    )
    movie_b_best = write_local_torrent(
        source / "Sintel.2010.720p.BluRay.torrent",
        length=1024**3,
    )
    movie_b_other = write_local_torrent(
        source / "Sintel.2010.1080p.BluRay.torrent",
        length=2 * 1024**3,
    )
    trashed = []
    monkeypatch.setattr(
        torrent_best.shell_utils,
        "trash",
        lambda args, path: (trashed.append(Path(path)), Path(path).unlink()),
    )
    args = SimpleNamespace(
        prefix=str(destination),
        simulate=False,
        dry_run=False,
        override_trash="trash",
    )
    state = torrent_best.RunState()

    assert torrent_best.process_local_torrents(
        args,
        [movie_a_best, movie_a_other, movie_b_best, movie_b_other],
        state,
    )

    assert (destination / movie_a_best.name).is_file()
    assert (destination / movie_b_best.name).is_file()
    assert set(trashed) == {movie_a_other, movie_b_other}
    assert not movie_a_other.exists()
    assert not movie_b_other.exists()
    assert state.torrents_downloaded == 2


def test_local_torrent_group_key_uses_title_and_year(tmp_path):
    cases = [
        ("[Example]2001.Example.Film.1968.1080p.BluRay.torrent", "2001 example film 1968"),
        ("[Example]Example-Title.1959.2005.DVD.480p.torrent", "example title 1959"),
        ("[Example]Elephants.Dream.576i.PAL.DVD5.torrent", "elephants dream"),
    ]

    for filename, expected in cases:
        assert torrent_best.local_torrent_group_key(tmp_path / filename) == expected
