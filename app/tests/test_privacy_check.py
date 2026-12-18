"""Datenschutz-Check (services/privacy_check.py): reine Analyse ohne DB und Netz.

Fixtures werden in ``tmp_path`` gebaut — so, wie eine Version nach dem
Entpacken unter ``uploads/<uuid>/v<n>/`` liegt.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app.services import privacy_check as pc

OWN = {"share.example.org", "pages.example.org"}


def _site(tmp_path: Path, files: dict[str, str | bytes]) -> Path:
    for name, content in files.items():
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, str):
            content = content.encode("utf-8")
        target.write_bytes(content)
    return tmp_path


def _run(tmp_path, files, entry="index.html", own=OWN):
    return pc.analyse(_site(tmp_path, files), entry, own)


def _hosts(report) -> dict[str, dict]:
    return {h["host"]: h for h in report["hosts"]}


def _missing(report) -> dict[str, dict]:
    return {m["ref"]: m for m in report["missing"]}


# --- fremde Hosts -------------------------------------------------------------


def test_google_fonts_is_warn(tmp_path):
    r = _run(tmp_path, {"index.html": (
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Roboto">'
    )})
    assert r["level"] == "warn"
    assert _hosts(r)["fonts.googleapis.com"]["category"] == "fonts"
    assert r["v"] == pc.ANALYZER_VERSION


def test_gtag_script_is_tracker_alert(tmp_path):
    r = _run(tmp_path, {"index.html": (
        '<script async src="https://www.googletagmanager.com/gtag/js?id=G-1"></script>'
    )})
    assert r["level"] == "alert"
    h = _hosts(r)["www.googletagmanager.com"]
    assert h["category"] == "tracker" and h["in_js"] is False


def test_protocol_relative_counts_as_https(tmp_path):
    r = _run(tmp_path, {"index.html": '<script src="//cdn.jsdelivr.net/npm/x@1/x.js"></script>'})
    h = _hosts(r)["cdn.jsdelivr.net"]
    assert h["category"] == "cdn"
    assert r["http_blocked"] == []


def test_srcset_poster_and_youtube_iframe(tmp_path):
    r = _run(tmp_path, {"index.html": (
        '<img srcset="https://a.example/1.png 1x, https://b.example/2.png 2x">'
        '<video poster="https://poster.example/p.jpg"></video>'
        '<iframe src="https://www.youtube-nocookie.com/embed/abc"></iframe>'
    )})
    hosts = _hosts(r)
    assert {"a.example", "b.example", "poster.example"} <= set(hosts)
    assert hosts["www.youtube-nocookie.com"]["category"] == "video"
    assert r["level"] == "warn"


def test_css_import_and_url_everywhere(tmp_path):
    r = _run(tmp_path, {
        "index.html": (
            '<link rel="stylesheet" href="css/s.css">'
            '<style>@import "https://imp.example/a.css"; '
            'body{background:url("https://style.example/b.png")}</style>'
            '<div style="background-image:url(https://attr.example/c.png)"></div>'
        ),
        "css/s.css": "/* url(https://comment.example/x) */ h1{background:url('https://zip.example/d.png')}",
    })
    hosts = set(_hosts(r))
    assert {"imp.example", "style.example", "attr.example", "zip.example"} <= hosts
    assert "comment.example" not in hosts


def test_script_literal_is_in_js_and_never_alert(tmp_path):
    r = _run(tmp_path, {
        "index.html": '<script>fetch("https://api.example.org/x")</script><script src="app.js"></script>',
        "app.js": "const t = 'https://www.google-analytics.com/collect';",
    })
    hosts = _hosts(r)
    assert hosts["api.example.org"]["in_js"] is True
    assert hosts["www.google-analytics.com"]["in_js"] is True
    assert r["level"] == "warn"


def test_links_and_forms_are_not_fetches(tmp_path):
    r = _run(tmp_path, {"index.html": (
        '<a href="https://link.example/">x</a>'
        '<form action="https://form.example/send"></form>'
        '<link rel="canonical" href="https://canon.example/">'
    )})
    assert r["hosts"] == []
    assert r["level"] == "ok"


def test_own_and_extra_hosts_ignored_case_insensitive(tmp_path):
    r = _run(
        tmp_path,
        {"index.html": (
            '<img src="https://Pages.Example.Org/x.png">'
            '<img src="https://SCHULE.example.org/logo.png">'
            '<img src="https://fremd.example/y.png">'
        )},
        own=OWN | {"schule.example.org"},
    )
    assert set(_hosts(r)) == {"fremd.example"}


def test_http_is_blocked_group(tmp_path):
    r = _run(tmp_path, {"index.html": '<img src="http://insecure.example/x.png">'})
    assert r["hosts"] == []
    assert [h["host"] for h in r["http_blocked"]] == ["insecure.example"]
    assert r["level"] == "warn"


def test_ignored_schemes(tmp_path):
    r = _run(tmp_path, {"index.html": (
        '<img src="data:image/png;base64,AAAA"><a href="mailto:a@b.example.org">m</a>'
        '<img src="blob:xyz"><iframe src="about:blank"></iframe><use href="#icon"/>'
    )})
    assert r["level"] == "ok"


# --- base64 ---------------------------------------------------------------------


def test_large_base64_reported_small_not(tmp_path):
    big = "A" * (300 * 1024)
    small = "A" * (10 * 1024)
    r = _run(tmp_path, {"index.html": (
        f'<img src="data:image/png;base64,{big}"><img src="data:image/png;base64,{small}">'
    )})
    assert len(r["blobs"]) == 1
    assert r["blobs"][0]["file"] == "index.html"
    assert r["blobs"][0]["kb"] == 300
    assert r["level"] == "warn"


# --- fehlende Dateien -------------------------------------------------------------


def test_missing_files_in_zip(tmp_path):
    r = _run(tmp_path, {
        "index.html": (
            '<link rel="stylesheet" href="css/s.css">'
            '<img src="img/fehlt.png">'
            '<img src="/bilder/x.png">'
            '<img src="img/bild.png">'
            '<img src="img/da.png?v=2#frag">'
            '<img src="_hs/api/x">'
            '<img src="../../etc/passwd">'
        ),
        "css/s.css": "h1{background:url(../img/da.png)}",
        "img/da.png": b"x",
        "img/Bild.PNG": b"x",
    })
    missing = _missing(r)
    assert missing["img/fehlt.png"]["hint"] is None
    assert missing["/bilder/x.png"]["hint"] == "leading_slash"
    assert missing["img/bild.png"]["hint"] == "case"
    assert missing["../../etc/passwd"]["hint"] is None
    assert "img/da.png?v=2#frag" not in missing
    assert "../img/da.png" not in missing
    assert not any(ref.startswith("_hs/") for ref in missing)
    assert r["level"] == "warn"


def test_traversal_is_never_read(tmp_path):
    site = tmp_path / "v1"
    _site(site, {"index.html": '<img src="../secret.png">'})
    (tmp_path / "secret.png").write_bytes(b"x")  # existiert außerhalb — zählt trotzdem als fehlend
    r = pc.analyse(site, "index.html", OWN)
    assert _missing(r)["../secret.png"]["hint"] is None


def test_single_file_with_relative_image(tmp_path):
    r = _run(tmp_path, {"index.html": '<img src="foto.jpg">'})
    assert _missing(r)["foto.jpg"]["file"] == "index.html"


def test_pdf_entry_has_nothing_to_check(tmp_path):
    r = _run(tmp_path, {"doc.pdf": b"%PDF-1.4"}, entry="doc.pdf")
    assert r["level"] == "ok"


# --- Robustheit und Grenzen ---------------------------------------------------------


def test_broken_html_and_utf8_do_not_raise(tmp_path):
    r = _run(tmp_path, {"index.html": b'<img src="https://x.example/a.png"<<div \xff\xfe <script>"unterminated'})
    assert r["level"] in {"ok", "warn"}
    assert "x.example" in _hosts(r)


def test_file_over_limit_sets_truncated(tmp_path, monkeypatch):
    monkeypatch.setattr(pc, "MAX_FILE_BYTES", 1024)
    r = _run(tmp_path, {
        "index.html": '<script src="big.js"></script>',
        "big.js": "x" * 2048 + "'https://hidden.example/'",
    })
    assert r["truncated"] is True
    assert "hidden.example" not in _hosts(r)


def test_real_size_limit_is_two_megabytes():
    assert pc.MAX_FILE_BYTES == 2 * 1024 * 1024
    assert pc.MAX_TOTAL_BYTES == 20 * 1024 * 1024


def test_forced_exception_gives_error(tmp_path, monkeypatch):
    def boom(*_a, **_kw):
        raise RuntimeError("kaputt")

    monkeypatch.setattr(pc, "_scan_document", boom)
    r = _run(tmp_path, {"index.html": "<p>x</p>"})
    assert r == {"v": pc.ANALYZER_VERSION, "level": "error"}


def test_hosts_capped_at_fifty(tmp_path):
    imgs = "".join(f'<img src="https://h{i}.example/x.png">' for i in range(80))
    r = _run(tmp_path, {"index.html": imgs})
    assert len(r["hosts"]) == 50
    assert r["hosts_total"] == 80


def test_samples_are_truncated(tmp_path):
    long_url = "https://long.example/" + "a" * 500
    r = _run(tmp_path, {"index.html": f'<img src="{long_url}">'})
    assert len(_hosts(r)["long.example"]["sample"]) <= pc.SAMPLE_LEN


@pytest.mark.parametrize(
    ("host", "category"),
    [
        ("fonts.gstatic.com", "fonts"),
        ("i.ytimg.com", "video"),
        ("player.vimeo.com", "video"),
        ("www.google-analytics.com", "tracker"),
        ("unpkg.com", "cdn"),
        ("example.org", "other"),
    ],
)
def test_categorize_suffix(host, category):
    assert pc.categorize(host) == category


def test_parse_extra_hosts():
    assert pc.parse_extra_hosts(" A.example.org \n\nb.example.org,a.example.org") == [
        "a.example.org",
        "b.example.org",
    ]
    assert pc.parse_extra_hosts("") == []


# --- Browser-Speicher --------------


def _storage(report) -> dict[tuple[str, str], int]:
    return {(s["api"], s["file"]): s["count"] for s in report["storage"]}


def test_inline_local_storage_is_warn(tmp_path):
    r = _run(tmp_path, {
        "index.html": "<script>localStorage.setItem('quiz', 1); localStorage.getItem('quiz')</script>",
    })
    assert _storage(r) == {("localStorage", "index.html"): 2}
    assert r["storage_total"] == 1
    assert r["level"] == "warn"


def test_js_file_session_storage_and_indexeddb(tmp_path):
    r = _run(tmp_path, {
        "index.html": '<script src="app.js"></script>',
        "app.js": "sessionStorage.x = 1;\nconst req = window.indexedDB.open('db');",
    })
    assert _storage(r) == {
        ("indexedDB", "app.js"): 1,
        ("sessionStorage", "app.js"): 1,
    }


def test_cookie_counts_only_when_written(tmp_path):
    r = _run(tmp_path, {
        "index.html": "<script>document.cookie = 'x=1'; document.cookie='y=2'</script>",
        "lesen.html": "<script>if (document.cookie == 'x') {}; const c = document.cookie;</script>",
    })
    assert _storage(r) == {("cookie", "index.html"): 2}


def test_event_attribute_counts(tmp_path):
    r = _run(tmp_path, {"index.html": '<button onclick="localStorage.clear()">Neu</button>'})
    assert _storage(r) == {("localStorage", "index.html"): 1}


def test_word_in_text_or_css_is_not_storage(tmp_path):
    r = _run(tmp_path, {
        "index.html": "<p>localStorage ist ein Speicher.</p><style>.localStorage{color:red}</style>",
        "style.css": ".sessionStorage { color: red }",
    })
    assert r["storage"] == []
    assert r["level"] == "ok"


def test_similar_names_are_not_storage(tmp_path):
    r = _run(tmp_path, {"index.html": "<script>const myLocalStorageX = 1; localStorageHelper();</script>"})
    assert r["storage"] == []


def test_tracker_with_storage_stays_alert(tmp_path):
    r = _run(tmp_path, {
        "index.html": (
            '<script src="https://www.googletagmanager.com/gtag/js?id=G-1"></script>'
            "<script>localStorage.a = 1</script>"
        ),
    })
    assert r["level"] == "alert"
    assert r["storage_total"] == 1


def test_storage_capped(tmp_path):
    files = {"index.html": "<p>leer</p>"}
    for i in range(pc.MAX_STORAGE + 5):
        files[f"js/f{i:02d}.js"] = "localStorage.x = 1"
    r = _run(tmp_path, files)
    assert len(r["storage"]) == pc.MAX_STORAGE
    assert r["storage_total"] == pc.MAX_STORAGE + 5


def test_report_v1_is_outdated():
    assert pc.ANALYZER_VERSION >= 2
    assert not pc.is_current({"v": 1, "hk": "abc"}, "abc")
    assert pc.is_current({"v": pc.ANALYZER_VERSION, "hk": "abc"}, "abc")
