"""Texte des décisions CJUE : formats de Cellar, choix multiples et échecs."""
import pytest
import requests

from france_opendata import cjue

BASE = "http://publications.europa.eu/resource/cellar/abc"


class FausseSession:
    """Rend les réponses prévues par adresse et garde les en-têtes envoyés."""

    def __init__(self, reponses):
        self.reponses, self.accept = reponses, []

    def get(self, url, headers=None, **_):
        self.accept.append(headers["Accept"])
        statut, corps = self.reponses[url]
        r = requests.Response()
        r.status_code, r._content, r.encoding, r.url = statut, corps.encode(), "utf-8", url
        return r


def _adresse(celex):
    return f"{cjue.RESOURCE_BASE}/{celex}"


def test_demande_html_et_xhtml():
    s = FausseSession({_adresse("62012CJ0383"): (
        200, "<html><head><title>62012CJ0383</title></head><body><p>ARRÊT DE LA COUR</p></body></html>")})
    assert cjue.fetch_text("62012CJ0383", s) == ("62012CJ0383", "62012CJ0383 ARRÊT DE LA COUR")
    assert "text/html" in s.accept[0] and "application/xhtml+xml" in s.accept[0]


def test_choix_multiple_garde_la_version_la_plus_longue():
    liens = "".join(f'<li><a href="{BASE}.{f}">x</a></li>' for f in ("01/DOC_1", "03/DOC_1", "03/DOC_2"))
    s = FausseSession({
        _adresse("62013TJ0412"): (300, f"<html><body>{liens}</body></html>"),
        f"{BASE}.01/DOC_1": (200, "<title>abrégé</title><p>Parties</p>"),
        f"{BASE}.03/DOC_1": (200, "<title>complet</title><p>ARRÊT DU TRIBUNAL</p>"),
        f"{BASE}.03/DOC_2": (200, "<p>Dispositif et signatures</p>"),
    })
    assert cjue.fetch_text("62013TJ0412", s) == (
        "complet", "complet ARRÊT DU TRIBUNAL Dispositif et signatures")


def test_sans_texte_francais():
    assert cjue.fetch_text("62012TJ0270", FausseSession({_adresse("62012TJ0270"): (404, "")})) == ("", "")


@pytest.mark.parametrize("statut", [202, 300, 429, 503])
def test_echec_de_la_source_leve(statut):
    s = FausseSession({_adresse("62012CJ0383"): (statut, "")})
    with pytest.raises(requests.HTTPError):
        cjue.fetch_text("62012CJ0383", s)
