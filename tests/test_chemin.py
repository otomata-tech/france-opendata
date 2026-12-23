"""Contrôle des identifiants de chemin : refus nommé avant tout appel amont. Offline."""
import pytest
import requests

from france_opendata import (EgaproClient, FrenchTechClient, GpuClient, OpendatasoftClient,
                             SireneClient, SitadelClient, cjue, jade_live)
from france_opendata.chemin import segment, siren, siret
from france_opendata.erreurs import ParametreInvalide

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
