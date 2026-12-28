"""Recherches de SireneClient : période courante, forme des valeurs, liste vide. Hors réseau."""
import pytest
import requests

from france_opendata import SireneClient
from france_opendata.erreurs import ParametreInvalide


class _Reponse:
    def __init__(self, statut=200, corps=None, texte=""):
        self.status_code, self.ok, self._corps, self.text = statut, statut < 400, corps or {}, texte

    def json(self):
        return self._corps


@pytest.fixture
def appels(monkeypatch):
    recus = []

    def get(url, params=None, **_):
        recus.append((url.rsplit("/", 1)[1], params))
        return _Reponse(corps={"etablissements": [], "unitesLegales": []})

    monkeypatch.setattr(requests, "get", get)
    return recus


@pytest.fixture
def client():
    return SireneClient(api_key="x")


def test_siret_etat_et_activite_dans_la_meme_periode_courante(client, appels):
    client.search_siret(naf=["62.01Z", "63"], postal_code="13001")
    assert appels[0][1]["q"] == (
        "periode(etatAdministratifEtablissement:A AND (activitePrincipaleEtablissement:62.01Z"
        " OR activitePrincipaleEtablissement:63.*) AND -dateFin:*) AND codePostalEtablissement:13001")


def test_siret_les_champs_non_historises_restent_hors_periode(client, appels):
    client.search_siret(employees=["11"], legal_categories=["5710"], city="La Ciotat", name="Boulangerie du port",
                        date_min="2020-01-01", active_only=False, headquarters_only=True)
    assert appels[0][1]["q"] == (
        "etablissementSiege:true AND (trancheEffectifsEtablissement:11) AND (categorieJuridiqueUniteLegale:5710)"
        ' AND libelleCommuneEtablissement:"LA CIOTAT" AND denominationUniteLegale:"Boulangerie du port"'
        " AND dateCreationEtablissement:[2020-01-01 TO *]")


def test_siren_nom_et_categories_exclues_sont_appliques(client, appels):
    client.search(name="Otomata", exclude_legal=["1000"], employees=["11"], date_max="2020-12-31")
    client.search(params={"name": "Otomata", "exclude_legal": ["1000"], "employees": ["11"], "date_max": "2020-12-31"})
    assert appels[0] == appels[1]
    assert appels[0][1]["q"] == (
        'periode(etatAdministratifUniteLegale:A AND -categorieJuridiqueUniteLegale:1000 AND denominationUniteLegale:"Otomata"'
        " AND -dateFin:*) AND (trancheEffectifsUniteLegale:11) AND dateCreationUniteLegale:[* TO 2020-12-31]")


def test_etablissements_actifs_sur_la_periode_courante(client, appels):
    client.get_establishments("552100554")
    assert appels[0][1]["q"] == "siren:552100554 AND periode(etatAdministratifEtablissement:A AND -dateFin:*)"


@pytest.mark.parametrize("parametre, valeur", [
    ("naf", ["6201Z"]), ("naf", "62"), ("naf", ["62*"]), ("naf", [None]), ("employees", ["99"]),
    ("legal_categories", ["57"]), ("postal_code", "1300"), ("postal_code", "13001 13002"), ("city", '"'),
    ("name", " \\ "), ("date_min", "2020"), ("date_max", "2020-02-30")])
def test_valeur_mal_formee_refusee_avant_tout_appel(client, appels, parametre, valeur):
    with pytest.raises(ParametreInvalide) as e:
        client.search_siret(**{parametre: valeur})
    assert e.value.parametre == parametre and appels == []


def test_un_texte_reste_entre_ses_guillemets(client, appels):
    client.search_siret(name='A" \\"B', active_only=False)
    assert appels[0][1]["q"] == 'denominationUniteLegale:"A B"'


def test_rien_trouve_rend_une_liste_vide(client, monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *a, **k: _Reponse(404, texte="Aucun élément trouvé pour q=…"))
    assert client.search_siret(name="x")["etablissements"] == []
    assert client.search(name="x")["header"]["total"] == 0
    assert client.get_establishments("552100554") == []


def test_une_autre_erreur_remonte(client, monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *a, **k: _Reponse(404, texte="Not Found"))
    with pytest.raises(Exception, match="404"):
        client.search_siret(name="x")
