"""PubMed (E-utilities) et Europe PMC : requêtes envoyées, notices rendues, erreurs amont.

Offline : `requests.get` de chaque module est remplacé ; la cadence PubMed est mise à zéro.
"""
import pytest

from france_opendata import europepmc, pubmed
from france_opendata.erreurs import ParametreInvalide
from france_opendata.europepmc import EuropePmcClient
from france_opendata.pubmed import PubmedClient, PubmedErreur


class _Resp:
    status_code = 200

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload

    def raise_for_status(self):
        pass


def _api(monkeypatch, module, reponses):
    appels = []

    def _get(url, params=None, timeout=None, **kw):
        appels.append((url, params or {}))
        return _Resp(reponses[len(appels) - 1])

    monkeypatch.setattr(module.requests, "get", _get)
    return appels


RESUME = {"uid": "31978945", "title": "Titre.", "fulljournalname": "Revue", "source": "Rev",
          "pubdate": "2020 Feb 20", "pubtype": ["Journal Article"], "lang": ["eng"],
          "authors": [{"name": "Zhu N", "authtype": "Author"}, {"name": "Groupe", "authtype": "CollectiveName"}],
          "articleids": [{"idtype": "doi", "value": "10.1056/x"}, {"idtype": "pmc", "value": "PMC1"}]}


@pytest.fixture(autouse=True)
def _sans_attente(monkeypatch):
    monkeypatch.setattr(pubmed, "INTERVALLE", 0)


def test_pubmed_recherche_esearch_puis_esummary(monkeypatch):
    appels = _api(monkeypatch, pubmed, [
        {"esearchresult": {"count": "2694", "idlist": ["31978945", "1"], "querytranslation": "trad"}},
        {"result": {"uids": ["31978945", "1"], "31978945": RESUME, "1": {"uid": "1", "error": "x"}}},
    ])
    r = PubmedClient().rechercher("glioblastoma AND france[ad]", limit=2, offset=10)
    assert appels[0][0].endswith("/esearch.fcgi")
    assert appels[0][1]["term"] == "glioblastoma AND france[ad]" and appels[0][1]["retstart"] == 10
    assert appels[0][1]["sort"] == "pub_date" and appels[0][1]["tool"] == pubmed.OUTIL
    assert appels[1][1]["id"] == "31978945,1"
    assert r["total"] == 2694 and r["traduction"] == "trad"
    a = r["articles"]
    assert len(a) == 1 and a[0]["doi"] == "10.1056/x" and a[0]["pmcid"] == "PMC1"
    assert a[0]["auteurs"] == ["Zhu N"] and a[0]["lien"] == "https://pubmed.ncbi.nlm.nih.gov/31978945/"


def test_pubmed_erreur_dans_une_reponse_200_leve(monkeypatch):
    _api(monkeypatch, pubmed, [{"esearchresult": {"ERROR": "Empty Term"}}])
    with pytest.raises(PubmedErreur):
        PubmedClient().rechercher("((")


def test_pubmed_pmid_inconnu_rend_none(monkeypatch):
    _api(monkeypatch, pubmed, [{"result": {"uids": ["9"], "9": {"uid": "9", "error": "cannot get document summary"}}}])
    assert PubmedClient().article("9") is None


def test_pubmed_cadence_espace_les_appels(monkeypatch):
    attentes = []
    monkeypatch.setattr(pubmed, "INTERVALLE", 0.35)
    monkeypatch.setattr(pubmed.time, "sleep", attentes.append)
    monkeypatch.setattr(pubmed, "_dernier", [pubmed.time.monotonic()])
    pubmed._cadence()
    assert attentes and 0 < attentes[0] <= 0.35


@pytest.mark.parametrize("appel,parametre", [
    (lambda c: c.rechercher("x"), "query"),
    (lambda c: c.rechercher("abc", limit=101), "limit"),
    (lambda c: c.rechercher("abc", tri="auteur"), "tri"),
    (lambda c: c.article("PMC1"), "pmid"),
])
def test_pubmed_refus_d_entree(monkeypatch, appel, parametre):
    appels = _api(monkeypatch, pubmed, [])
    with pytest.raises(ParametreInvalide) as e:
        appel(PubmedClient())
    assert e.value.parametre == parametre and appels == []


NOTICE = {"id": "31978945", "source": "MED", "pmid": "31978945", "doi": "10.1056/nejmoa2001017",
          "title": "Titre", "authorString": "Zhu N.", "journalInfo": {"journal": {"title": "Revue"}},
          "pubYear": "2020", "isOpenAccess": "Y", "abstractText": "Résumé",
          "fullTextUrlList": {"fullTextUrl": [{"availability": "Open access", "documentStyle": "pdf",
                                               "site": "Unpaywall", "url": "https://x/y.pdf"}]}}


def test_europepmc_recherche_et_curseur(monkeypatch):
    appels = _api(monkeypatch, europepmc, [{"hitCount": 7876, "nextCursorMark": "C2", "resultList": {"result": [NOTICE]}}])
    r = EuropePmcClient().rechercher('glioblastoma AND AFF:"France"', limit=2, curseur="C1")
    assert appels[0][1]["cursorMark"] == "C1" and appels[0][1]["resultType"] == "lite"
    assert r["total"] == 7876 and r["curseur_suivant"] == "C2"
    assert r["articles"][0]["lien"] == "https://europepmc.org/article/MED/31978945"
    assert r["articles"][0]["base"] == "MED" and "source" not in r["articles"][0]
    assert "resume" not in r["articles"][0]


def test_europepmc_derniere_page_sans_curseur_suivant(monkeypatch):
    _api(monkeypatch, europepmc, [{"hitCount": 1, "nextCursorMark": "*", "resultList": {"result": [NOTICE]}}])
    assert EuropePmcClient().rechercher("abc")["curseur_suivant"] is None


def test_europepmc_article_par_doi_avec_resume(monkeypatch):
    appels = _api(monkeypatch, europepmc, [{"hitCount": 1, "resultList": {"result": [NOTICE]}}])
    a = EuropePmcClient().article(doi="10.1056/NEJMoa2001017")
    assert appels[0][1]["query"] == 'DOI:"10.1056/NEJMoa2001017"' and appels[0][1]["resultType"] == "core"
    assert a["resume"] == "Résumé" and a["acces_libre"] is True
    assert a["textes_integraux"][0]["url"] == "https://x/y.pdf"


def test_europepmc_ne_rend_pas_une_autre_notice(monkeypatch):
    _api(monkeypatch, europepmc, [{"hitCount": 1, "resultList": {"result": [{**NOTICE, "pmid": "1"}]}}])
    assert EuropePmcClient().article(pmid="31978945") is None


@pytest.mark.parametrize("kw,parametre", [
    ({}, "pmid"), ({"pmid": "1", "doi": "10.1/x"}, "pmid"), ({"doi": "nejm"}, "doi"),
    ({"doi": '10.1/x" OR "y'}, "doi"),
])
def test_europepmc_refus_d_entree(monkeypatch, kw, parametre):
    appels = _api(monkeypatch, europepmc, [])
    with pytest.raises(ParametreInvalide) as e:
        EuropePmcClient().article(**kw)
    assert e.value.parametre == parametre and appels == []
