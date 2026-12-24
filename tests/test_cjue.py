"""Texte des décisions CJUE : formats de Cellar, choix multiples et échecs."""
import json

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
        statut, corps, *type_ = self.reponses[url]
        r = requests.Response()
        r.status_code, r._content, r.encoding, r.url = statut, corps.encode(), "utf-8", url
        r.headers["Content-Type"] = type_[0] if type_ else "text/html;charset=UTF-8"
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


def test_choix_multiple_ecarte_les_images():
    liens = "".join(f'<li><a href="{BASE}.02/{f}">x</a></li>' for f in ("DOC_1", "DOC_2"))
    image = (200, "\x89PNG\x00\x00", "image/png;charset=UTF-8")
    texte = (200, "<title>arrêt</title><p>ARRÊT DU TRIBUNAL</p>")
    reponses = {_adresse("62006TJ0215"): (300, f"<html><body>{liens}</body></html>"),
                f"{BASE}.02/DOC_1": texte, f"{BASE}.02/DOC_2": image}
    assert cjue.fetch_text("62006TJ0215", FausseSession(reponses)) == (
        "arrêt", "arrêt ARRÊT DU TRIBUNAL")
    with pytest.raises(requests.HTTPError):
        cjue.fetch_text("62006TJ0215", FausseSession({**reponses, f"{BASE}.02/DOC_1": image}))


def test_sans_texte_francais():
    assert cjue.fetch_text("62012TJ0270", FausseSession({_adresse("62012TJ0270"): (404, "")})) == ("", "")


@pytest.mark.parametrize("statut", [202, 300, 429, 503])
def test_echec_de_la_source_leve(statut):
    s = FausseSession({_adresse("62012CJ0383"): (statut, "")})
    with pytest.raises(requests.HTTPError):
        cjue.fetch_text("62012CJ0383", s)


class SessionListe:
    """Rend une même liste SPARQL et garde les requêtes envoyées."""

    def __init__(self, lignes):
        self.lignes, self.requetes = lignes, []

    def get(self, url, params=None, **_):
        self.requetes.append(params["query"])
        r = requests.Response()
        r.status_code, r.encoding = 200, "utf-8"
        r._content = json.dumps({"results": {"bindings": [
            {"celex": {"value": c}, "date": {"value": d}, "type": {"value": f"http://x/{t}"}}
            for c, d, t in self.lignes]}}).encode()
        return r


def test_liste_en_une_requete_et_sans_doublon():
    s = SessionListe([("62024TO0658(01)", "2025-04-11", "ORDER"), ("62024CJ0018", "2025-04-10", "JUDG"),
                      ("62024TO0658(01)", "2025-04-10", "ORDER")])
    lues = list(cjue.iter_decisions(2025, s, with_text=False))
    assert [(d["id"], d["date_dec"]) for d in lues] == [
        ("62024TO0658(01)", "2025-04-11"), ("62024CJ0018", "2025-04-10")]
    assert len(s.requetes) == 1 and "OFFSET" not in s.requetes[0]


def test_liste_coupee_leve(monkeypatch):
    monkeypatch.setattr(cjue, "MAX_LIGNES", 1)
    with pytest.raises(RuntimeError, match="coupée"):
        list(cjue.iter_decisions(2025, SessionListe([("62024CJ0018", "2025-04-10", "JUDG")]), with_text=False))
