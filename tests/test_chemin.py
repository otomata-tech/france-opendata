"""Contrôle des identifiants de chemin : refus nommé avant tout appel amont. Offline."""
import re

import pytest
import requests

from france_opendata import (BodaccClient, EgaproClient, FrenchTechClient, GpuClient, OpendatasoftClient,
                             SireneClient, SitadelClient, cjue, jade_live)
from france_opendata.beges import BegesClient
from france_opendata.chemin import commune, segment, siren, siret
from france_opendata.decp import clause_titulaire
from france_opendata.dpe import DpeClient
from france_opendata.erreurs import ParametreInvalide
from france_opendata.lannuaire import LannuaireClient
from france_opendata.osm import _selector_clause

REFUSES = ["", " ", ".", "..", "a/b", "a\\b", None]


@pytest.mark.parametrize("valeur", REFUSES)
def test_segment_refuse(valeur):
    with pytest.raises(ParametreInvalide) as e:
        segment("jeu", valeur)
    assert e.value.parametre == "jeu"


@pytest.mark.parametrize("valeur, attendu", [
    ("consommation-annuelle", "consommation-annuelle"), ("ORCE_514948_20261218.xml_CE", "ORCE_514948_20261218.xml_CE"),
    ("62019CJ0123(01)", "62019CJ0123%2801%29"), ("a b?c#d", "a%20b%3Fc%23d"), ("a%2Fb", "a%252Fb")])
def test_segment_encode_le_reste(valeur, attendu):
    assert segment("jeu", valeur) == attendu


@pytest.mark.parametrize("controle, bon", [(siren, "552100554"), (siret, "55210055400013")])
def test_forme_siren_siret(controle, bon):
    assert controle(f" {bon} ") == bon
    for mauvais in (*REFUSES, bon[:-1], bon + "0", "٥" * len(bon), bon + "\n1"):
        with pytest.raises(ParametreInvalide):
            controle(mauvais)


def test_un_siren_avec_espaces_est_lu():
    assert siren("552 100 554") == "552100554"


def test_forme_commune():
    assert [commune(c) for c in ("59350", "2a004", "97411")] == ["59350", "2A004", "97411"]
    for mauvais in (*REFUSES, "5935", "593500", "2C004", '59350" or 1=1'):
        with pytest.raises(ParametreInvalide):
            commune(mauvais)


@pytest.mark.parametrize("filtre", [
    DpeClient._qs('x" OR y:"z', None), clause_titulaire('1" or 1=1 or "', False), _selector_clause('shop=a"]["b')])
def test_une_valeur_ne_ferme_pas_ses_guillemets(filtre):
    """Les guillemets reçus tombent : il n'en reste que deux par valeur."""
    hors_valeurs = re.sub(r'"[^"]*"', "V", filtre)
    assert '"' not in hors_valeurs and hors_valeurs in (
        "type_batiment:V", "(titulaire_id_1 = V or titulaire_id_2 = V or titulaire_id_3 = V)", "[V=V]")


@pytest.fixture
def sans_reseau(monkeypatch):
    def _interdit(*a, **kw):
        raise AssertionError("appel amont avant le contrôle")
    monkeypatch.setattr(requests.Session, "request", _interdit)


APPELS = {
    "gpu_doc_id": lambda v: GpuClient().pieces(v),
    "dataset_id": lambda v: OpendatasoftClient("https://x.fr").dataset(v),
    "dataset_id ": lambda v: OpendatasoftClient("https://x.fr").records(v),
    "dataset_id  ": lambda v: OpendatasoftClient("https://x.fr").export_url(v),
    "fmt": lambda v: OpendatasoftClient("https://x.fr").export("jeu", v),
    "rid": lambda v: SitadelClient().metadata(v),
    "rid ": lambda v: SitadelClient().query(v, "logements"),
    "endpoint": lambda v: FrenchTechClient().taxonomy_terms(v),
    "siren": lambda v: SireneClient(api_key="x").get_by_siren(v),
    "siret": lambda v: SireneClient(api_key="x").get_siret(v),
    "siren ": lambda v: EgaproClient().declaration(v, 2024),
    "siren  ": lambda v: EgaproClient().latest_declaration(v),
    "siren   ": lambda v: SireneClient(api_key="x").get_headquarters(v),
    "siren    ": lambda v: SireneClient(api_key="x").get_establishments(v),
    "siren     ": lambda v: BodaccClient().search_by_siren(v),
    "siren      ": lambda v: LannuaireClient().services(siren=v or " "),
    "code_commune": lambda v: LannuaireClient().services(code_commune=v or " "),
    "naf": lambda v: BegesClient().bilans(naf=v or " "),
    "year": lambda v: EgaproClient().declaration("552100554", v),
    "celex": lambda v: cjue.fetch_text(v),
    "decision_id": lambda v: jade_live.fetch_text(v),
    "juri": lambda v: list(jade_live.iter_decisions(v, "2026-01-01", "2026-01-02")),
}


@pytest.mark.parametrize("cle", APPELS)
@pytest.mark.parametrize("valeur", ["", "..", "a/b"])
def test_chaque_client_refuse_avant_l_appel(sans_reseau, cle, valeur):
    with pytest.raises(ParametreInvalide) as e:
        APPELS[cle](valeur)
    assert e.value.parametre == cle.strip()
