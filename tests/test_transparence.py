"""Transparence Santé : la clause envoyée au portail, la forme rendue, l'agrégat et la source.

Offline : le client Opendatasoft est remplacé par un enregistreur.
"""
import pytest

from france_opendata import transparence as T
from france_opendata.erreurs import ParametreInvalide
from france_opendata.transparence import TransparenceSanteClient

LIGNE = {"lien_interet": "remuneration", "identifiant_unique": "FSP1", "montant": 653.0,
         "date": "2026-03-11T00:00:00+00:00", "convention_liee": "FSP0",
         "raison_sociale": "LABO A", "numero_siren": "123456789", "identite": "NOM", "prenom": "Prénom",
         "beneficiaire_type": "RPPS/ADELI", "beneficiaire_identifiant": "10100000001",
         "profession_libelle": "Médecin", "ville": "CAEN CEDEX 9", "dep_code": "14",
         "date_publication": "2026-09-01T00:00:00+00:00", "statut": "Publié"}


class _Ods:
    def __init__(self, results):
        self.results, self.appels = results, []

    def records(self, dataset, **kw):
        self.appels.append((dataset, kw))
        return {"total_count": 61, "results": [dict(r) for r in self.results]}

    def dataset(self, dataset):
        return {"metas": {"default": {"license": "CC BY-NC-SA 4.0", "data_processed": "2026-11-19T03:10:12+00:00"}}}


def _client(results=()):
    c = TransparenceSanteClient()
    c.ods = _Ods(list(results))
    return c


def test_clause_combine_les_filtres():
    w = T.clause(entreprise='labo "x', rpps="10100000001", departement="2a",
                 types=["avantage", "convention"], date_min="2023-01-01", date_max="2023-12-31")
    assert w == ('search(raison_sociale, "labo  x") and beneficiaire_type="RPPS/ADELI" and '
                 'beneficiaire_identifiant="10100000001" and dep_code="2A" and '
                 'lien_interet in ("avantage", "convention") and date >= date\'2023-01-01\' '
                 "and date <= date'2023-12-31'")


def test_recherche_rend_declarations_et_source_sans_adresse():
    c = _client([{**LIGNE, "adresse": "1 rue X"}])
    r = c.rechercher(rpps="10100000001", limit=5, offset=10)
    dataset, kw = c.ods.appels[0]
    assert dataset == "declarations" and kw["order_by"] == "date desc"
    assert kw["limit"] == 5 and kw["offset"] == 10 and "adresse" not in kw["select"]
    d = r["declarations"][0]
    assert r["total"] == 61 and d["date"] == "2026-03-11" and d["convention_liee"] == "FSP0"
    assert d["beneficiaire"]["identifiant"] == "10100000001" and "1 rue X" not in repr(d)
    s = r["source"]
    assert s["licence"] == "CC BY-NC-SA 4.0" and s["donnees_traitees_le"].startswith("2026-11-19")
    assert "commerciale" in s["restriction"] and s["attribution"]


def test_montant_absent_reste_absent():
    d = _client([{**LIGNE, "montant": None}]).rechercher(siren="123456789")["declarations"][0]
    assert d["montant"] is None


def test_agregat_par_entreprise_dit_s_il_reste_des_groupes():
    groupe = {"raison_sociale": "LABO A", "numero_siren": "123456789", "lien_interet": "convention",
              "montant_total": 2600.0, "declarations": 4, "premiere": "2023-09-22T00:00:00+00:00",
              "derniere": "2025-07-17T00:00:00+00:00"}
    c = _client([groupe] * 3)
    r = c.par_entreprise(rpps="10100000001", limit=2)
    kw = c.ods.appels[0][1]
    assert kw["group_by"] == "raison_sociale,numero_siren,lien_interet" and kw["limit"] == 3
    assert r["suite"] is True and len(r["groupes"]) == 2 and "total" not in r
    assert r["groupes"][0] == {"entreprise": {"raison_sociale": "LABO A", "siren": "123456789"},
                               "type": "convention", "montant_total": 2600.0, "declarations": 4,
                               "premiere": "2023-09-22", "derniere": "2025-07-17"}
    assert _client([groupe]).par_entreprise(rpps="10100000001", limit=2)["suite"] is False


@pytest.mark.parametrize("kw,parametre", [
    ({}, "entreprise"),
    ({"types": ["avantage"]}, "entreprise"),
    ({"rpps": "123"}, "rpps"),
    ({"siren": "12345678A"}, "siren"),
    ({"departement": "7"}, "departement"),
    ({"entreprise": "labo", "types": ["don"]}, "types"),
    ({"entreprise": "labo", "date_min": "01/01/2023"}, "date_min"),
    ({"entreprise": "a"}, "entreprise"),
    ({"entreprise": "labo", "limit": 101}, "limit"),
    ({"entreprise": "labo", "offset": 9_990, "limit": 20}, "offset"),
])
def test_refus_d_entree_avant_tout_appel(kw, parametre):
    c = _client()
    with pytest.raises(ParametreInvalide) as e:
        c.rechercher(**kw)
    assert e.value.parametre == parametre and c.ods.appels == []
