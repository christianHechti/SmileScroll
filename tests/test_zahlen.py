"""YouTube-Zahlen abholen -- mit nachgestellten Antworten, ohne Netz."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest

from goodnews_shorts import zahlen
from goodnews_shorts.errors import UploadError
from goodnews_shorts.project import Project


def _antworten(analytics_ok: bool = True, zusatz_ok: bool = True):
    def handler(req: httpx.Request) -> httpx.Response:
        p = req.url.path
        q = dict(req.url.params)
        if p.endswith("/channels"):
            return httpx.Response(
                200, json={"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}]}
            )
        if p.endswith("/playlistItems"):
            if q.get("pageToken") == "s2":
                return httpx.Response(200, json={"items": [{"contentDetails": {"videoId": "c"}}]})
            return httpx.Response(
                200,
                json={
                    "nextPageToken": "s2",
                    "items": [
                        {"contentDetails": {"videoId": "a"}},
                        {"contentDetails": {"videoId": "b"}},
                    ],
                },
            )
        if p.endswith("/videos"):
            assert q["id"] == "a,b,c"

            def video(vid, titel, tag, views, status="public"):
                return {
                    "id": vid,
                    "status": {"privacyStatus": status},
                    "snippet": {"title": titel, "publishedAt": f"2026-12-{tag}T16:00:00Z"},
                    "contentDetails": {"duration": "PT1M3S" if vid == "b" else "PT24S"},
                    "statistics": {"viewCount": str(views), "likeCount": "3"},
                }

            return httpx.Response(
                200,
                json={
                    "items": [
                        video("a", "Blauwale kehren zurück #goodnews", "01", 335),
                        video("b", "3 gute Nachrichten der Woche #goodnews", "02", 38),
                        video("c", "Geplant", "20", 0, status="private"),
                    ]
                },
            )
        if "youtubeanalytics" in str(req.url):
            if q["metrics"] == "engagedViews":
                if not zusatz_ok:
                    return httpx.Response(400, text="Unknown identifier (engagedViews)")
                return httpx.Response(
                    200,
                    json={
                        "columnHeaders": [{"name": "video"}, {"name": "engagedViews"}],
                        "rows": [["a", 120]],
                    },
                )
            if not analytics_ok:
                return httpx.Response(403, text="insufficient permissions")
            return httpx.Response(
                200,
                json={
                    "columnHeaders": [{"name": n} for n in ("video",) + zahlen.KENNZAHLEN],
                    "rows": [["a", 330, 7.5, 31.2, 3, 0, 1]],
                },
            )
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handler))


def _projekt(ausgabe: Path, name: str, video_id: str, fassung: str | None) -> None:
    d = ausgabe / name
    p = Project(d)
    d.mkdir(parents=True)
    state = p.read_state()
    state.vermerke_upload("youtube", video_id, f"https://youtu.be/{video_id}", "public", True)
    p.write_state(state)
    if fassung:
        (d / "script.json").write_text(json.dumps({"prompt_fassung": fassung}), "utf-8")


def test_dauer():
    assert zahlen._dauer_s("PT24S") == 24
    assert zahlen._dauer_s("PT1M3S") == 63
    assert zahlen._dauer_s("PT1H") == 3600


def test_abholen_ordnet_projekte_zu_und_laesst_geplante_aus(tmp_path):
    _projekt(tmp_path, "2026-11-18-blauwale", "a", "21")
    _projekt(tmp_path, "2026-11-24-rueckblick-kw48", "b", None)
    with _antworten() as client:
        werte = zahlen.abholen(client, "t", tmp_path, heute=date(2026, 12, 11))
    assert [z.video_id for z in werte] == ["a", "b"]
    a, b = werte
    assert (a.projekt, a.prompt_fassung, a.rueckblick) == ("2026-11-18-blauwale", "21", False)
    assert a.analytics["averageViewPercentage"] == 31.2
    assert a.analytics["engagedViews"] == 120
    assert b.rueckblick and b.dauer_s == 63 and b.analytics == {}


def test_ohne_analytics_bleiben_die_zaehler(tmp_path):
    with _antworten(analytics_ok=False) as client:
        werte = zahlen.abholen(client, "t", tmp_path)
    assert werte[0].aufrufe == 335 and werte[0].analytics == {}


def test_unbekannte_zusatzkennzahl_schadet_nicht(tmp_path):
    with _antworten(zusatz_ok=False) as client:
        werte = zahlen.abholen(client, "t", tmp_path)
    assert "engagedViews" not in werte[0].analytics
    assert werte[0].analytics["views"] == 330


def test_fehlendes_leserecht_sagt_was_zu_tun_ist():
    def handler(req):
        return httpx.Response(403, text="Request had insufficient authentication scopes.")

    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as client,
        pytest.raises(UploadError, match="keine Zahlen"),
    ):
        zahlen.video_ids(client, "t")


def test_median_je_fassung_ohne_rueckblicke_und_junge(tmp_path):
    def v(vid, tag, aufrufe, fassung, rueckblick=False, prozent=None):
        return zahlen.VideoZahlen(
            vid,
            "x",
            f"2026-12-{tag:02d}T16:00:00+00:00",
            24,
            aufrufe,
            0,
            0,
            {"averageViewPercentage": prozent} if prozent is not None else {},
            prompt_fassung=fassung,
            rueckblick=rueckblick,
        )

    werte = [
        v("a", 1, 10, "21", prozent=20),
        v("b", 2, 30, "21", prozent=40),
        v("c", 3, 1000, "21"),
        v("d", 5, 5, "23"),
        v("e", 10, 999, "23"),
        v("f", 4, 777, "", rueckblick=True),
    ]
    gruppen = zahlen.nach_fassung(werte, datetime(2026, 12, 11, tzinfo=UTC), 2)
    assert [(g.name, g.anzahl, g.median_aufrufe, g.median_gesehen_prozent) for g in gruppen] == [
        ("v21", 3, 30, 30),
        ("v23", 1, 5, None),
    ]


def test_geblieben_ist_engaged_je_aufruf():
    def v(aufrufe, **analytics):
        return zahlen.VideoZahlen(
            "a", "x", "2026-12-01T16:00:00+00:00", 24, aufrufe, 0, 0, analytics
        )

    assert zahlen.geblieben_prozent(v(200, views=100, engagedViews=40)) == 40
    assert zahlen.geblieben_prozent(v(200, views=100)) is None
    assert zahlen.geblieben_prozent(v(0, views=0, engagedViews=0)) is None

    werte = [v(50, views=50, engagedViews=10), v(300, views=300, engagedViews=120), v(99)]
    (g,) = zahlen.nach_fassung(werte, datetime(2026, 12, 11, tzinfo=UTC), 2)
    assert g.median_geblieben_prozent == 30
    assert g.unter_100 == 2


def test_speichern(tmp_path):
    z = zahlen.VideoZahlen("a", "x", "2026-12-01T16:00:00+00:00", 24, 5, 0, 0)
    pfad = zahlen.speichern([z], tmp_path / "zahlen", datetime(2026, 12, 11, 9, 30, tzinfo=UTC))
    assert pfad.name == "youtube-2026-12-11-0930.json"
    assert json.loads(pfad.read_text("utf-8"))["videos"][0]["video_id"] == "a"
