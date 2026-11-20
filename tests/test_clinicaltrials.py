"""ClinicalTrials.gov : ce que la recherche demande au registre, et ce que la fiche rend.

Offline : `requests.get` du module est remplacé par un enregistreur.
"""
import pytest

from france_opendata import clinicaltrials as C
from france_opendata.clinicaltrials import ClinicalTrialsClient
from france_opendata.erreurs import ParametreInvalide


class _Resp:
    def __init__(self, status, payload):
        self.status_code, self._payload = status, payload

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise C.requests.HTTPError(f"{self.status_code}", response=self)


def _api(monkeypatch, status=200, payload=None):
    appels = []

    def _get(url, params=None, timeout=None, **kw):
        appels.append((url, params or {}))
        return _Resp(status, payload)

    monkeypatch.setattr(C.requests, "get", _get)
    return appels


ETUDE = {
    "protocolSection": {
        "identificationModule": {"nctId": "NCT03958240", "briefTitle": "Titre", "acronym": "DECIDE"},
        "statusModule": {"overallStatus": "RECRUITING",
                         "startDateStruct": {"date": "2020-01-17", "type": "ACTUAL"},
                         "completionDateStruct": {"date": "2033-01", "type": "ESTIMATED"}},
        "sponsorCollaboratorsModule": {"leadSponsor": {"name": "Institut X"}},
        "designModule": {"studyType": "INTERVENTIONAL", "phases": ["PHASE2"],
                         "enrollmentInfo": {"count": 100}},
        "conditionsModule": {"conditions": ["Glioblastoma"]},
        "armsInterventionsModule": {"interventions": [{"type": "DRUG", "name": "Produit A"}]},
        "descriptionModule": {"briefSummary": "Résumé"},
        "contactsLocationsModule": {"locations": [
            {"facility": "Hôpital A", "city": "Toulouse", "zip": "31059", "country": "France",
             "status": "RECRUITING", "contacts": [{"name": "Investigateur", "email": "x@y.fr"}]},
            {"facility": "Hospital B", "city": "Boston", "country": "United States"},
        ]},
    },
    "hasResults": False,
}


def test_recherche_passe_les_criteres_et_le_filtre_de_pays(monkeypatch):
    appels = _api(monkeypatch, payload={"totalCount": 25, "studies": [ETUDE], "nextPageToken": "TOK"})
    r = ClinicalTrialsClient().rechercher(condition="glioblastoma", promoteur="Institut X",
                                          statuts=["RECRUITING"], limit=5, page_token="AVANT")
    url, params = appels[0]
    assert url == C.API
    assert params["query.cond"] == "glioblastoma" and params["query.spons"] == "Institut X"
    assert params["filter.advanced"] == "AREA[LocationCountry]France"
    assert params["filter.overallStatus"] == "RECRUITING"
    assert params["pageSize"] == 5 and params["pageToken"] == "AVANT"
    assert r["total"] == 25 and r["page_suivante"] == "TOK"
    e = r["essais"][0]
    assert e["nb_sites_pays"] == 1 and e["villes_pays"] == ["Toulouse"]
    assert "sites_pays" not in e
    assert e["dates"]["fin"] == {"date": "2033-01", "estimee": True}
    assert e["lien"] == "https://clinicaltrials.gov/study/NCT03958240"


def test_recherche_monde_entier_sans_filtre_de_pays(monkeypatch):
    appels = _api(monkeypatch, payload={"totalCount": 0, "studies": []})
    r = ClinicalTrialsClient().rechercher(intervention="x", pays=None)
    assert "filter.advanced" not in appels[0][1]
    assert r == {"total": 0, "essais": [], "page_suivante": None}


def test_fiche_rend_les_sites_du_pays_sans_contact_nominatif(monkeypatch):
    _api(monkeypatch, payload=ETUDE)
    e = ClinicalTrialsClient().essai("nct03958240")
    assert e["sites_pays"] == [{"etablissement": "Hôpital A", "ville": "Toulouse",
                                "code_postal": "31059", "statut": "RECRUITING"}]
    assert "x@y.fr" not in repr(e) and "Investigateur" not in repr(e)
    assert e["resume"] == "Résumé" and e["interventions"] == [{"type": "DRUG", "nom": "Produit A"}]


def test_essai_inconnu_rend_none(monkeypatch):
    _api(monkeypatch, status=404, payload=None)
    assert ClinicalTrialsClient().essai("NCT09999999") is None


def test_panne_amont_leve(monkeypatch):
    _api(monkeypatch, status=503, payload=None)
    with pytest.raises(C.requests.HTTPError):
        ClinicalTrialsClient().essai("NCT03958240")


@pytest.mark.parametrize("kw,parametre", [
    ({}, "condition"),
    ({"condition": "x", "statuts": ["RECRUTE"]}, "statuts"),
    ({"condition": "x", "limit": 0}, "limit"),
    ({"condition": "x", "pays": "France]OR[x"}, "pays"),
])
def test_refus_d_entree_avant_tout_appel(monkeypatch, kw, parametre):
    appels = _api(monkeypatch)
    with pytest.raises(ParametreInvalide) as e:
        ClinicalTrialsClient().rechercher(**kw)
    assert e.value.parametre == parametre and appels == []


def test_identifiant_mal_forme_refuse(monkeypatch):
    appels = _api(monkeypatch)
    with pytest.raises(ParametreInvalide):
        ClinicalTrialsClient().essai("NCT123")
    assert appels == []
