"""CTIS : les critères envoyés au portail, les codes traduits, la fiche et ses sites.

Offline : `requests.post` / `requests.get` du module sont remplacés.
"""
import pytest

from france_opendata import ctis
from france_opendata.ctis import CtisClient, ReponseInattendue
from france_opendata.erreurs import ParametreInvalide


class _Resp:
    status_code = 200

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload

    def raise_for_status(self):
        pass


LIGNE = {"ctNumber": "2024-520051-24-00", "ctStatus": 4, "ctTitle": "Titre", "shortTitle": "Court",
         "trialPhase": "Therapeutic exploratory (Phase II)", "conditions": "Breast cancer",
         "sponsor": "Institut X", "trialCountries": ["France:4", "Spain:4"],
         "decisionDateOverall": "18/08/2025"}
DOSSIER = {
    "ctNumber": "2024-520051-24-00", "ctStatus": "Authorised", "publishDate": "2026-07-25",
    "authorizedApplication": {
        "authorizedPartI": {
            "products": [{"productDictionaryInfo": {"prodName": "Elacestrant",
                                                    "activeSubstanceName": "ELACESTRANT", "pharmForm": "TABLET"}}],
            "trialDetails": {"clinicalTrialIdentifiers": {"publicTitle": "Titre public"}},
        },
        "authorizedPartsII": [
            {"mscInfo": {"countryName": "France", "trialStatus": "Authorised", "decisionDate": "2025-08-18",
                         "hasRecruitmentStarted": True},
             "recruitmentSubjectCount": 140,
             "trialSites": [{"organisationAddressInfo": {
                 "organisation": {"name": "Institut X"},
                 "address": {"city": "Villejuif", "postcode": "94800"}},
                 "departmentName": "Oncologie", "personInfo": {"lastName": "Nom", "email": "nom@x.fr"}}]},
            {"mscInfo": {"countryName": "Spain"}, "trialSites": [{"organisationAddressInfo": {
                "organisation": {"name": "Hospital Y"}, "address": {"city": "Madrid"}}}]},
        ],
    },
}


def _api(monkeypatch, recherche=None, dossier=None):
    appels = []

    def _post(url, json=None, timeout=None, **kw):
        appels.append(("POST", url, json))
        return _Resp(recherche if recherche is not None else
                     {"pagination": {"totalRecords": 1, "currentPage": 1, "totalPages": 1}, "data": [LIGNE]})

    def _get(url, timeout=None, **kw):
        appels.append(("GET", url, None))
        return _Resp(dossier if dossier is not None else DOSSIER)

    monkeypatch.setattr(ctis.requests, "post", _post)
    monkeypatch.setattr(ctis.requests, "get", _get)
    return appels


def test_recherche_traduit_pays_et_statuts_en_codes_du_portail(monkeypatch):
    appels = _api(monkeypatch)
    r = CtisClient().rechercher(condition="breast cancer", pays=["fr"], statuts=[3, 4], limit=2)
    _, url, corps = appels[0]
    assert url == f"{ctis.BASE}/search"
    assert corps["searchCriteria"] == {"medicalCondition": "breast cancer", "msc": [250], "status": [3, 4]}
    assert corps["pagination"] == {"page": 1, "size": 2}
    e = r["essais"][0]
    assert r["total"] == 1 and e["statut"] == "Ongoing, recruiting" and e["statut_code"] == 4
    assert e["pays"] == ["France", "Spain"]
    assert e["lien"] == "https://euclinicaltrials.eu/ctis-public/view/2024-520051-24-00"


def test_code_de_statut_inconnu_n_est_pas_devine(monkeypatch):
    _api(monkeypatch, recherche={"pagination": {}, "data": [{**LIGNE, "ctStatus": 99}]})
    e = CtisClient().rechercher(texte="x")["essais"][0]
    assert e["statut"] is None and e["statut_code"] == 99


def test_reponse_hors_forme_leve(monkeypatch):
    _api(monkeypatch, recherche={"message": "maintenance"})
    with pytest.raises(ReponseInattendue):
        CtisClient().rechercher(texte="x")


def test_fiche_complete_la_ligne_par_le_dossier_sans_contact_nominatif(monkeypatch):
    appels = _api(monkeypatch)
    f = CtisClient().essai("2024-520051-24-00")
    assert appels[0] == ("GET", f"{ctis.BASE}/retrieve/2024-520051-24-00", None)
    assert appels[1][2]["searchCriteria"] == {"number": "2024-520051-24-00"}
    assert f["phase"] == "Therapeutic exploratory (Phase II)" and f["statut_autorisation"] == "Authorised"
    assert f["produits_detail"] == [{"nom": "Elacestrant", "substance": "ELACESTRANT", "forme": "TABLET"}]
    assert f["statut_pays"]["effectif_prevu"] == 140
    assert f["sites_pays"] == [{"etablissement": "Institut X", "service": "Oncologie",
                                "ville": "Villejuif", "code_postal": "94800"}]
    assert "nom@x.fr" not in repr(f)


def test_fiche_d_un_autre_pays(monkeypatch):
    _api(monkeypatch)
    f = CtisClient().essai("2024-520051-24-00", pays="ES")
    assert [s["ville"] for s in f["sites_pays"]] == ["Madrid"]


def test_numero_inconnu_rend_none(monkeypatch):
    appels = _api(monkeypatch, dossier={})
    assert CtisClient().essai("2099-999999-99-00") is None
    assert len(appels) == 1


@pytest.mark.parametrize("kw,parametre", [
    ({}, "texte"),
    ({"texte": "x", "pays": ["US"]}, "pays"),
    ({"texte": "x", "statuts": [13]}, "statuts"),
    ({"texte": "x", "limit": 51}, "limit"),
])
def test_refus_d_entree_avant_tout_appel(monkeypatch, kw, parametre):
    appels = _api(monkeypatch)
    with pytest.raises(ParametreInvalide) as e:
        CtisClient().rechercher(**kw)
    assert e.value.parametre == parametre and appels == []


def test_numero_mal_forme_refuse(monkeypatch):
    appels = _api(monkeypatch)
    with pytest.raises(ParametreInvalide):
        CtisClient().essai("2024-5200")
    assert appels == []
