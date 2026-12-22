"""Licences de spectacle : lecture du fichier publié, filtres, regroupement, export.

Offline : le CSV est fourni en lignes, aucun téléchargement.
"""
import pytest

from france_opendata import culture_spectacle as cs
from france_opendata.erreurs import ParametreInvalide

VALEURS = {
    "numero_recepisse": "PLATESV-1", "statut_recepisse": "Valide", "categorie": "2",
    "type_declarant": "une association de loi 1901 ou 1908", "raison_sociale": "THEATRE",
    "siren_siret": "12345678900011", "code_naf_ape": "90.01Z", "region_siret": "Corse",
    "departement_siret": "Haute-Corse", "date_depot_dossier": "2025-01-01",
    "geoloc_cp_siret": "42.5, 9.25",
}


def _csv(*lignes, champs=cs.CHAMPS):
    def cellule(v):
        return '"' + v.replace('"', '""') + '"'
    texte = "\n".join([",".join(champs)] + [
        ",".join(cellule({**VALEURS, **l}.get(c, "")) for c in champs) for l in lignes])
    return texte.split("\n")


def _client(*lignes, **kw):
    c = cs.SpectacleClient(**kw)
    c.charges = 0

    def charge():
        c.charges += 1
        return cs.charger(_csv(*lignes), lignes_min=1)
    c._charger = charge
    return c


def test_naf_est_un_prefixe_avec_ou_sans_point():
    c = _client({"code_naf_ape": "90.01Z"}, {"code_naf_ape": "90.01Z - Arts du spectacle vivant"},
                {"code_naf_ape": "9001Z"}, {"code_naf_ape": "90.02Z"},
                {"code_naf_ape": "changement vers 90.01Z"})
    assert c.search(naf="90.01Z")["total_count"] == 3
    assert c.search(naf="9001z")["total_count"] == 3
    assert c.search(naf="90")["total_count"] == 4


def test_search_valide_par_defaut_plus_recent_dabord_et_pagine():
    c = _client({"numero_recepisse": "a", "date_depot_dossier": "2024-01-01"},
                {"numero_recepisse": "b", "date_depot_dossier": "2026-01-01"},
                {"numero_recepisse": "c", "statut_recepisse": "Expiré"})
    r = c.search(limit=1)
    assert r["total_count"] == 2 and [x["numero_recepisse"] for x in r["results"]] == ["b"]
    assert c.search(limit=1, offset=1)["results"][0]["numero_recepisse"] == "a"


def test_ligne_vide_en_null_et_geoloc_en_coordonnees():
    x = _client({"geoloc_cp_siret": ""}).search()["results"][0]
    assert x["nom_lieu"] is None and x["geoloc_cp_siret"] is None
    assert _client({}).search()["results"][0]["geoloc_cp_siret"] == {"lon": 9.25, "lat": 42.5}


def test_get_rend_tous_les_statuts_dun_siren():
    c = _client({}, {"statut_recepisse": "Expiré"}, {"siren_siret": "99912345678900"})
    assert c.get("123456789")["total_count"] == 2


def test_stats_compte_trie_et_dit_le_nombre_de_groupes():
    c = _client({}, {}, {"region_siret": "Bretagne"}, {"region_siret": ""})
    r = c.stats("region_siret", where_filters={"status": "Valide"}, limit=1)
    assert r == {"total_count": 3, "results": [{"region_siret": "Corse", "n": 2}]}


@pytest.mark.parametrize("appel, parametre", [
    (lambda c: c.stats("raison_sociale; DROP TABLE les"), "group_by"),
    (lambda c: c.search(order_by="date_depot_dossier desc, 1"), "order_by"),
    (lambda c: c.search(status="valide"), "status"),
    (lambda c: c.search(categorie="4"), "categorie"),
    (lambda c: c.export_url("parquet"), "fmt"),
    (lambda c: c.export_url(naf="90.01Z"), "naf"),
])
def test_refus_dentree_nomme_le_parametre(appel, parametre):
    with pytest.raises(ParametreInvalide) as e:
        appel(_client({}))
    assert e.value.parametre == parametre


def test_un_joker_dans_une_valeur_reste_litteral():
    assert _client({}).search(type_declarant_like="%")["total_count"] == 0


def test_export_filtre_ou_refuse_au_dela_du_plafond(monkeypatch):
    c = _client({}, {})
    url = c.export_url(status="Valide", region="Corse")
    assert url.startswith(f"{cs.EXPORT_URL}/csv/?")
    assert "statut_recepisse__exact=Valide" in url and "region_siret__exact=Corse" in url
    monkeypatch.setattr(cs, "EXPORT_MAX", 1)
    with pytest.raises(ParametreInvalide, match="datasets/r/"):
        c.export_url(status="Valide")


def test_champ_multiligne_et_separateur_point_virgule():
    base = cs.charger(_csv({"nom_lieu": "salle\nannexe"}, {}), lignes_min=1)
    assert base.execute("SELECT nom_lieu FROM les").fetchall() == [("salle\nannexe",), (None,)]
    lignes = [";".join(cs.CHAMPS), ";".join(["x"] * len(cs.CHAMPS))]
    assert cs.charger(lignes, lignes_min=1).execute("SELECT count(*) FROM les").fetchone() == (1,)


def test_fichier_tronque_ou_colonne_absente_leve():
    with pytest.raises(cs.FichierInattendu, match="tronqué"):
        cs.charger(_csv({}))
    with pytest.raises(cs.FichierInattendu, match="siren_siret"):
        cs.charger(_csv({}, champs=[c for c in cs.CHAMPS if c != "siren_siret"]), lignes_min=1)
    with pytest.raises(cs.FichierInattendu):
        cs.charger(["<!doctype html><html></html>"])


def test_le_fichier_est_garde_puis_recharge_apres_le_ttl():
    c = _client({})
    c.search(), c.search()
    assert c.charges == 1
    c.ttl = -1
    c.search()
    assert c.charges == 2
