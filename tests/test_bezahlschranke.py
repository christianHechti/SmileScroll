"""Erkennung der Bezahlschranke in Stufe 1."""

from __future__ import annotations

from goodnews_shorts.stages.extract import detect_paywall

TEXT = "Wort " * 300


def test_merkwort_im_skript_ist_keine_schranke():
    """medicalxpress, 09.11.2026: 'paywall' nur im Code eines Spendenhinweises."""
    html = (
        "<html><head><script>var paywall_config={allowskip:!0};"
        "function paywall_html(e){}</script><style>.paywall{}</style></head>"
        "<body><article>Der ganze Artikel.</article></body></html>"
    )
    assert detect_paywall(html, TEXT) is None


def test_merkwort_im_markup_ist_eine_schranke():
    html = '<html><body><div class="paywall">Jetzt abonnieren</div></body></html>'
    assert "paywall" in detect_paywall(html, TEXT)


def test_schema_org_im_json_ld_zaehlt_weiter():
    html = (
        '<html><head><script type="application/ld+json">'
        '{"isAccessibleForFree": false}</script></head><body>x</body></html>'
    )
    assert "isAccessibleForFree" in detect_paywall(html, TEXT)


def test_zu_kurzer_text_gilt_als_leseprobe():
    assert "Leseprobe" in detect_paywall("<html><body>x</body></html>", "kurz")
