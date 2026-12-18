"""SCORM-Pakete, Etappe 1.

Manifest-Auswertung (ohne DB) und der Weg Upload → Abspielseite.
"""
from __future__ import annotations

import io
import os
import zipfile

import pytest

from app.exceptions import AppError
from app.services import scorm

# --- Testpakete ------------------------------------------------------------

MANIFEST_12 = """<?xml version="1.0" encoding="UTF-8"?>
<manifest identifier="M1" version="1"
  xmlns="http://www.imsproject.org/xsd/imscp_rootv1p1p2"
  xmlns:adlcp="http://www.adlnet.org/xsd/adlcp_rootv1p2">
  <metadata><schema>ADL SCORM</schema><schemaversion>1.2</schemaversion></metadata>
  <organizations default="ORG1">
    <organization identifier="ORG1">
      <title>Bruchrechnen</title>
      <item identifier="I1" identifierref="R1">
        <title>Einführung</title>
        <adlcp:masteryscore>80</adlcp:masteryscore>
      </item>
    </organization>
  </organizations>
  <resources>
    <resource identifier="R1" type="webcontent" adlcp:scormtype="sco" href="sco/index.html">
      <file href="sco/index.html"/>
    </resource>
  </resources>
</manifest>
""".encode("utf-8")

MANIFEST_2004 = """<?xml version="1.0" encoding="UTF-8"?>
<manifest identifier="M2" version="1"
  xmlns="http://www.imsglobal.org/xsd/imscp_v1p1"
  xmlns:adlcp="http://www.adlnet.org/xsd/adlcp_v1p3"
  xmlns:imsss="http://www.imsglobal.org/xsd/imsss">
  <metadata><schema>ADL SCORM</schema><schemaversion>2004 4th Edition</schemaversion></metadata>
  <organizations default="ORG">
    <organization identifier="ORG">
      <title>Kurs</title>
      <item identifier="K1">
        <title>Kapitel 1</title>
        <item identifier="S1" identifierref="R1" parameters="?lang=de"><title>Teil A</title></item>
        <item identifier="S2" identifierref="R2"><title>Teil B</title>
          <adlcp:dataFromLMS>start=2</adlcp:dataFromLMS>
        </item>
      </item>
      <item identifier="HIDDEN" identifierref="R1" isvisible="false"><title>Versteckt</title></item>
      <item identifier="S3" identifierref="R3"><title>Test</title></item>
      <imsss:sequencing><imsss:controlMode choice="true" flow="true"/></imsss:sequencing>
    </organization>
  </organizations>
  <resources xml:base="content/">
    <resource identifier="R1" type="webcontent" adlcp:scormType="sco" href="a/start.html"/>
    <resource identifier="R2" type="webcontent" adlcp:scormType="sco" xml:base="b/" href="start.html"/>
    <resource identifier="R3" type="webcontent" adlcp:scormType="sco" href="test.html#q1"/>
  </resources>
</manifest>
""".encode("utf-8")

FILES_2004 = ["imsmanifest.xml", "content/a/start.html", "content/b/start.html", "content/test.html"]

SCO_HTML = b"<!doctype html><html><head><title>SCO</title></head><body><h1>SCO</h1></body></html>"


def _zip(entries: dict[str, bytes], *, stored: bool = False) -> bytes:
    buf = io.BytesIO()
    method = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
    with zipfile.ZipFile(buf, "w", method) as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return buf.getvalue()


def _scorm12_zip() -> bytes:
    return _zip({"imsmanifest.xml": MANIFEST_12, "sco/index.html": SCO_HTML})


def _scorm2004_zip() -> bytes:
    return _zip({name: (MANIFEST_2004 if name == "imsmanifest.xml" else SCO_HTML) for name in FILES_2004})


# --- Manifest-Auswertung ---------------------------------------------------

def test_parse_scorm12_single_sco():
    m = scorm.parse_manifest(MANIFEST_12, ["imsmanifest.xml", "sco/index.html"])
    assert m["standard"] == "1.2"
    assert m["title"] == "Bruchrechnen"
    units = scorm.launchable(m)
    assert [u["key"] for u in units] == ["I1"]
    assert units[0]["href"] == "sco/index.html"
    assert units[0]["mastery_score"] == 80
    assert scorm.first_launch_path(m) == "sco/index.html"


def test_parse_scorm2004_multi_sco_tree():
    m = scorm.parse_manifest(MANIFEST_2004, FILES_2004)
    assert m["standard"] == "2004-4"
    # Ordnerknoten bleibt im Baum, unsichtbare Einheit fehlt.
    assert [i["key"] for i in m["items"]] == ["K1", "S3"]
    assert m["items"][0]["href"] is None
    units = scorm.launchable(m)
    assert [u["key"] for u in units] == ["S1", "S2", "S3"]
    # xml:base auf resources und resource, Parameter und Anker bleiben erhalten.
    assert units[0]["href"] == "content/a/start.html?lang=de"
    assert units[1]["href"] == "content/b/start.html"
    assert units[1]["data_from_lms"] == "start=2"
    assert units[2]["href"] == "content/test.html#q1"
    assert scorm.sco_count(m) == 3
    assert "controlMode" in m["sequencing_xml"]


def test_parse_rejects_missing_launch_file():
    with pytest.raises(AppError) as exc:
        scorm.parse_manifest(MANIFEST_12, ["imsmanifest.xml"])
    assert exc.value.detail["code"] == "SCORM_INVALID"
    assert "sco/index.html" in exc.value.detail["message"]


def test_parse_rejects_path_outside_package():
    bad = MANIFEST_12.replace(b'href="sco/index.html">', b'href="../../etc/passwd">')
    with pytest.raises(AppError) as exc:
        scorm.parse_manifest(bad, ["imsmanifest.xml", "sco/index.html"])
    assert exc.value.detail["code"] == "SCORM_INVALID"


def test_parse_rejects_entities():
    evil = (
        b'<?xml version="1.0"?><!DOCTYPE m [<!ENTITY a "aaaaaaaaaa">'
        b'<!ENTITY b "&a;&a;&a;&a;&a;">]><manifest>&b;</manifest>'
    )
    with pytest.raises(AppError) as exc:
        scorm.parse_manifest(evil, ["imsmanifest.xml"])
    assert exc.value.detail["code"] == "SCORM_INVALID"


def test_parse_rejects_garbage_and_wrong_root():
    for data in (b"kein xml", b"<?xml version='1.0'?><foo/>"):
        with pytest.raises(AppError) as exc:
            scorm.parse_manifest(data, ["imsmanifest.xml"])
        assert exc.value.detail["code"] == "SCORM_INVALID"


def test_parse_limits_number_of_units():
    with pytest.raises(AppError) as exc:
        scorm.parse_manifest(MANIFEST_2004, FILES_2004, max_items=2)
    assert "mehr als 2" in exc.value.detail["message"]


def test_parse_without_organization_uses_sco_resources():
    data = MANIFEST_12.replace(b"<organizations default=\"ORG1\">", b"<organizations>")
    start = data.index(b"<organizations>")
    end = data.index(b"</organizations>") + len(b"</organizations>")
    data = data[:start] + b"<organizations/>" + data[end:]
    m = scorm.parse_manifest(data, ["imsmanifest.xml", "sco/index.html"])
    assert [u["key"] for u in scorm.launchable(m)] == ["R1"]


def test_parse_duplicate_identifier():
    data = MANIFEST_2004.replace(b'identifier="S2"', b'identifier="S1"')
    with pytest.raises(AppError) as exc:
        scorm.parse_manifest(data, FILES_2004)
    assert "mehrfach" in exc.value.detail["message"]


# --- Upload und Auslieferung ------------------------------------------------

def _enable(client, **extra):
    r = client.put("/api/v1/admin/settings", json={"scorm_enabled": True, **extra})
    assert r.status_code == 204, r.text


def _upload(client, blob, *, kind=None, filename="kurs.zip", title="Kurs"):
    data = {"title": title, "is_public": "true"}
    if kind:
        data["kind"] = kind
    return client.post(
        "/api/v1/pages",
        files={"file": (filename, io.BytesIO(blob), "application/zip")},
        data=data,
    )


def _slug(client, page_id):
    return client.get(f"/api/v1/pages/{page_id}/shares").json()["data"][0]["slug"]


def test_disabled_dropzone_keeps_old_behaviour(client, completed_setup):
    r = _upload(client, _scorm12_zip())
    assert r.status_code == 422
    assert "index.html" in r.text


def test_disabled_scorm_button_is_refused(client, completed_setup):
    r = _upload(client, _scorm12_zip(), kind="scorm")
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "SCORM_DISABLED"


def test_dropzone_detects_scorm_and_player_is_served(client, pages_client, completed_setup):
    _enable(client)
    r = _upload(client, _scorm2004_zip())
    assert r.status_code == 201, r.text
    page = r.json()["data"]
    assert page["kind"] == "scorm"
    assert page["sco_count"] == 3

    slug = _slug(client, page["id"])
    hop = pages_client.get(f"/p/{slug}", follow_redirects=False)
    assert hop.status_code == 301
    assert hop.headers["location"] == f"/p/{slug}/"

    doc = pages_client.get(f"/p/{slug}/")
    assert doc.status_code == 200
    assert 'id="hs-scorm-config"' in doc.text
    assert "scorm2004.min.js" in doc.text
    assert "content/a/start.html?lang=de" in doc.text
    assert doc.headers["cache-control"] == "no-store"

    asset = pages_client.get(f"/p/{slug}/content/b/start.html")
    assert asset.status_code == 200
    assert asset.content == SCO_HTML  # unverändert, kein eingefügtes Skript


def test_player_counts_access_once(client, pages_client, completed_setup):
    _enable(client)
    page = _upload(client, _scorm12_zip()).json()["data"]
    slug = _slug(client, page["id"])
    pages_client.get(f"/p/{slug}/")
    pages_client.get(f"/p/{slug}/sco/index.html")
    stats = client.get(f"/api/v1/pages/{page['id']}/stats").json()["data"]
    assert stats["total"] == 1


def test_scorm_button_rejects_plain_zip(client, completed_setup):
    _enable(client)
    r = _upload(client, _zip({"index.html": SCO_HTML}), kind="scorm")
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "SCORM_INVALID"


def test_plain_zip_with_index_still_html(client, completed_setup):
    _enable(client)
    r = _upload(client, _zip({"index.html": SCO_HTML}))
    assert r.status_code == 201
    assert r.json()["data"]["kind"] == "html"


def test_scorm_size_limit(client, completed_setup):
    _enable(client, scorm_max_upload_mb=1)
    big = _zip(
        {"imsmanifest.xml": MANIFEST_12, "sco/index.html": SCO_HTML, "sco/video.bin": os.urandom(1_200_000)},
        stored=True,
    )
    r = _upload(client, big)
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "SCORM_TOO_LARGE"


def test_scorm_limit_above_normal_limit(client, completed_setup, monkeypatch):
    """Ein SCORM-Paket darf größer sein als die normale Upload-Grenze."""
    from app.services import storage

    monkeypatch.setattr(storage, "_max_upload_bytes", lambda: 500_000)
    _enable(client, scorm_max_upload_mb=5)
    blob = _zip(
        {"imsmanifest.xml": MANIFEST_12, "sco/index.html": SCO_HTML, "sco/video.bin": os.urandom(800_000)},
        stored=True,
    )
    assert _upload(client, blob).status_code == 201
    plain = _zip({"index.html": SCO_HTML, "big.bin": os.urandom(800_000)}, stored=True)
    assert _upload(client, plain).status_code == 413


def test_new_version_must_keep_kind(client, completed_setup):
    _enable(client)
    scorm_page = _upload(client, _scorm12_zip()).json()["data"]
    r = client.post(
        f"/api/v1/pages/{scorm_page['id']}/upload",
        files={"file": ("seite.html", io.BytesIO(SCO_HTML), "text/html")},
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "KIND_MISMATCH"

    r = client.post(
        f"/api/v1/pages/{scorm_page['id']}/upload",
        files={"file": ("kurs.zip", io.BytesIO(_scorm2004_zip()), "application/zip")},
    )
    assert r.status_code == 200, r.text

    html_page = _upload(client, _zip({"index.html": SCO_HTML}), title="Normal").json()["data"]
    r = client.post(
        f"/api/v1/pages/{html_page['id']}/upload",
        files={"file": ("kurs.zip", io.BytesIO(_scorm12_zip()), "application/zip")},
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "KIND_MISMATCH"


def test_rollback_keeps_manifest(client, pages_client, completed_setup):
    _enable(client)
    page = _upload(client, _scorm12_zip()).json()["data"]
    client.post(
        f"/api/v1/pages/{page['id']}/upload",
        files={"file": ("kurs.zip", io.BytesIO(_scorm2004_zip()), "application/zip")},
    )
    r = client.post(f"/api/v1/pages/{page['id']}/rollback", json={"version": 1})
    assert r.status_code == 204, r.text
    slug = _slug(client, page["id"])
    doc = pages_client.get(f"/p/{slug}/")
    assert "scorm12.min.js" in doc.text
    assert "sco/index.html" in doc.text


def test_admin_settings_validation(client, completed_setup):
    r = client.put("/api/v1/admin/settings", json={"scorm_max_upload_mb": 0})
    assert r.status_code == 422
    view = client.get("/api/v1/admin/settings").json()["data"]
    assert view["scorm_enabled"] is False
    assert view["scorm_max_upload_mb"] == 50


def test_dashboard_shows_button_only_when_enabled(client, completed_setup):
    assert 'x-ref="scormInput"' not in client.get("/dashboard").text
    _enable(client)
    assert 'x-ref="scormInput"' in client.get("/dashboard").text


# --- Etappe 2: Stand je Code und Einheit auf dem Server ---------------------

from app.services import scorm_results  # noqa: E402
from app.services import settings as settings_repo  # noqa: E402


def _saving_scorm(client, db, blob=None, mode="resume"):
    settings_repo.set_value(db, "responses_enabled", True)
    db.commit()
    _enable(client)
    page = _upload(client, blob or _scorm2004_zip()).json()["data"]
    share = client.get(f"/api/v1/pages/{page['id']}/shares").json()["data"][0]
    r = client.put(f"/api/v1/page-shares/{share['id']}", json={"responses_mode": mode})
    assert r.status_code == 200, r.text
    return page, r.json()["data"]


def _code(pages_client, slug):
    r = pages_client.post(f"/p/{slug}/_hs/join", json={})
    assert r.status_code == 201, r.text
    return r.json()["data"]["code"]


def test_player_gets_api_only_with_saving(client, pages_client, db, completed_setup):
    _enable(client)
    page = _upload(client, _scorm12_zip()).json()["data"]
    slug = _slug(client, page["id"])
    assert '"mode": "off"' in pages_client.get(f"/p/{slug}/").text

    _page, share = _saving_scorm(client, db)
    doc = pages_client.get(f"/p/{share['slug']}/").text
    assert '"mode": "resume"' in doc
    assert f'"api": "/p/{share["slug"]}/_hs"' in doc


def test_scorm_state_roundtrip_and_total(client, pages_client, db, completed_setup):
    _page, share = _saving_scorm(client, db, mode="collect")
    base = f"/p/{share['slug']}/_hs/scorm"
    code = _code(pages_client, share["slug"])
    h = {"X-HS-Code": code}

    assert pages_client.get(f"{base}/S1", headers=h).json()["data"] == {
        "cmi": {}, "reset": False, "page_version": 1
    }
    cmi = {
        "cmi.location": "3",
        "cmi.suspend_data": "x" * 1000,
        "cmi.completion_status": "completed",
        "cmi.success_status": "passed",
        "cmi.score.scaled": "0.8",
        "cmi.total_time": "PT1H2M3S",
        "cmi.session_time": "PT5M",
        "kein.cmi": "weg",
    }
    r = pages_client.put(f"{base}/S1", json={"cmi": cmi}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["completion"] == "completed"

    stored = pages_client.get(f"{base}/S1", headers=h).json()["data"]["cmi"]
    assert stored["cmi.location"] == "3"
    assert "cmi.session_time" not in stored and "kein.cmi" not in stored

    over = pages_client.get(base, headers=h).json()["data"]["units"]
    assert over == {"S1": {"completion": "completed", "success": "passed", "score_scaled": 0.8}}

    rows = client.get(f"/api/v1/page-shares/{share['id']}/responses").json()["data"]
    assert rows[0]["score"] == pytest.approx(0.8)
    assert rows[0]["submitted_at"] is None  # erst eine von drei Einheiten

    for key in ("S2", "S3"):
        pages_client.put(
            f"{base}/{key}",
            json={"cmi": {"cmi.completion_status": "completed", "cmi.score.raw": "5", "cmi.score.max": "10"}},
            headers=h,
        )
    rows = client.get(f"/api/v1/page-shares/{share['id']}/responses").json()["data"]
    assert rows[0]["score"] == pytest.approx((0.8 + 0.5 + 0.5) / 3)
    assert rows[0]["submitted_at"] is not None


def test_scorm_state_rules(client, pages_client, db, completed_setup):
    _page, share = _saving_scorm(client, db)
    base = f"/p/{share['slug']}/_hs/scorm"
    code = _code(pages_client, share["slug"])
    h = {"X-HS-Code": code}
    assert pages_client.get(f"{base}/S1", headers={"X-HS-Code": "AAAAAAAA"}).status_code == 404
    r = pages_client.put(f"{base}/GIBTSNICHT", json={"cmi": {}}, headers=h)
    assert r.json()["error"]["code"] == "SCO_UNKNOWN"
    r = pages_client.put(f"{base}/S1", json={"cmi": "kaputt"}, headers=h)
    assert r.status_code == 422
    r = pages_client.put(f"{base}/S1", json={"cmi": {"cmi.suspend_data": "x" * 300_000}}, headers=h)
    assert r.status_code == 413


def test_scorm_endpoints_reject_html_pages(client, pages_client, db, completed_setup):
    settings_repo.set_value(db, "responses_enabled", True)
    db.commit()
    page = _upload(client, _zip({"index.html": SCO_HTML}), title="Normal").json()["data"]
    share = client.get(f"/api/v1/pages/{page['id']}/shares").json()["data"][0]
    client.put(f"/api/v1/page-shares/{share['id']}", json={"responses_mode": "resume"})
    code = _code(pages_client, share["slug"])
    r = pages_client.get(f"/p/{share['slug']}/_hs/scorm", headers={"X-HS-Code": code})
    assert r.status_code == 404


def test_new_version_resets_state(client, pages_client, db, completed_setup):
    page, share = _saving_scorm(client, db)
    base = f"/p/{share['slug']}/_hs/scorm"
    code = _code(pages_client, share["slug"])
    h = {"X-HS-Code": code}
    pages_client.put(f"{base}/S1", json={"cmi": {"cmi.location": "7"}}, headers=h)
    client.post(
        f"/api/v1/pages/{page['id']}/upload",
        files={"file": ("kurs.zip", io.BytesIO(_scorm2004_zip()), "application/zip")},
    )
    data = pages_client.get(f"{base}/S1", headers=h).json()["data"]
    assert data == {"cmi": {}, "reset": True, "page_version": 2}


def test_teacher_view_detail_and_csv(client, pages_client, db, completed_setup):
    _page, share = _saving_scorm(client, db, mode="collect")
    base = f"/p/{share['slug']}/_hs/scorm"
    code = _code(pages_client, share["slug"])
    h = {"X-HS-Code": code}
    pages_client.put(
        f"{base}/S1",
        json={"cmi": {
            "cmi.completion_status": "completed",
            "cmi.score.scaled": "0.5",
            "cmi.total_time": "PT2M",
            "cmi.interactions.0.id": "q1",
            "cmi.interactions.0.description": "2 + 2",
            "cmi.interactions.0.learner_response": "=4",
            "cmi.interactions.0.result": "correct",
        }},
        headers=h,
    )
    api = f"/api/v1/page-shares/{share['id']}/responses"
    rows = client.get(api).json()["data"]
    assert rows[0]["scorm"] == {"completed": 1, "units": 3, "time_s": 120}

    detail = client.get(f"{api}/{rows[0]['id']}").json()["data"]
    units = detail["scorm_units"]
    assert [u["key"] for u in units] == ["S1", "S2", "S3"]
    assert units[0]["title"] == "Teil A"
    assert units[0]["interactions"][0]["response"] == "=4"
    assert units[1]["completion"] is None

    csv_units = client.get(f"{api}/export?format=csv").text
    assert "einheit;titel;status" in csv_units
    assert csv_units.count("\r\n") == 4  # Kopf + drei Einheiten
    assert ";Teil A;completed;;50;" in csv_units

    csv_answers = client.get(f"{api}/export?format=csv&part=interactions").text
    assert "'=4" in csv_answers  # CSV-Injection entschärft
    assert "2 + 2" in csv_answers

    page = client.get(f"/ergebnisse/{share['id']}")
    assert "Export CSV (Antworten)" in page.text


def _import_package(client, blob):
    return client.post(
        "/api/v1/imports/zip",
        files={"file": ("paket.htmlshare.zip", io.BytesIO(blob), "application/zip")},
    )


def test_package_roundtrip_keeps_scorm(client, pages_client, db, completed_setup):
    from app.models import Page

    _enable(client)
    page = _upload(client, _scorm2004_zip()).json()["data"]
    blob = client.get(f"/api/v1/pages/{page['id']}/export").content
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        import json as _json
        manifest = _json.loads(zf.read("manifest.json"))
    assert manifest["items"][0]["kind"] == "scorm"

    r = _import_package(client, blob)
    assert r.status_code == 200, r.text
    copy = db.get(Page, r.json()["data"]["root_page_ids"][0])
    assert copy.kind == "scorm"
    assert copy.entry_file == "content/a/start.html"
    slug = _slug(client, copy.id)
    assert 'id="hs-scorm-config"' in pages_client.get(f"/p/{slug}/").text

    # Instanz ohne SCORM: die Seite kommt als normales Bündel an, mit Hinweis.
    client.put("/api/v1/admin/settings", json={"scorm_enabled": False})
    r = _import_package(client, blob)
    data = r.json()["data"]
    db.expire_all()
    plain = db.get(Page, data["root_page_ids"][0])
    assert plain.kind == "html"
    assert data["skipped"] and "normale Seite" in data["skipped"][0]["reason"]


def test_summarize_scorm12_and_durations():
    s = scorm_results.summarize(
        "1.2", {"cmi.core.lesson_status": "passed", "cmi.core.score.raw": "45",
                "cmi.core.score.max": "50", "cmi.core.total_time": "0001:30:15.50"}
    )
    assert s["completion"] == "completed" and s["success"] == "passed"
    assert s["score_scaled"] == pytest.approx(0.9)
    assert s["total_time_s"] == 5415
    s = scorm_results.summarize("1.2", {"cmi.core.lesson_status": "incomplete", "cmi.core.score.raw": "70"})
    assert s["completion"] == "incomplete" and s["success"] is None
    assert s["score_scaled"] == pytest.approx(0.7)
    assert scorm_results.parse_duration("PT0S") == 0
    assert scorm_results.parse_duration("P1DT1M") == 86460
    assert scorm_results.parse_duration("quatsch") is None
