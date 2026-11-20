"""BDPM : lecture des fichiers tabulés (encodages, colonnes), recherche, fiche et sécurité.

Offline : `requests.get` du module sert des fichiers construits ici.
"""
import pytest

from france_opendata import bdpm
from france_opendata.bdpm import BdpmClient, BdpmInvalide
from france_opendata.erreurs import ParametreInvalide

CIS = "68634000"
FICHIERS = {
    "CIS_bdpm.txt": f"{CIS}\tADVIL 200 mg, comprimé enrobé\tcomprimé enrobé\torale\tAutorisation active\t"
                    "Procédure nationale\tCommercialisée\t29/05/1987\t\t\t HALEON FRANCE\tNon\r\n"
                    "60000001\tARRÊTÉ 1 mg\tcomprimé\torale\tAutorisation active\tProcédure nationale\t"
                    "Non commercialisée\t01/01/2000\t\t\t LABO\tNon\r\n",
    "CIS_CIP_bdpm.txt": f"{CIS}\t3400000\tboîte de 20\tPrésentation active\tDéclaration de commercialisation\t"
                        "01/01/2000\t3400934000000\toui\t65%\t2,00\t3,02\t1,02\t\n",
    "CIS_COMPO_bdpm.txt": f"{CIS}\tcomprimé\t02092\tIBUPROFÈNE\t200 mg\tun comprimé\tSA\t1\r\n"
                          "60000001\tcomprimé\t00001\tSUBSTANCE Z\t1 mg\tun comprimé\tSA\t1\r\n",
    "CIS_HAS_SMR_bdpm.txt": f"{CIS}\tCT-1\tInscription (CT)\t20200101\tImportant\tLe SMR est important…\r\n"
                            f"{CIS}\tCT-2\tRéévaluation\t20240101\tModéré\tModéré\r\n",
    "CIS_HAS_ASMR_bdpm.txt": f"{CIS}\tCT-1\tInscription (CT)\t20200101\tV\tPas d'amélioration\r\n",
    "HAS_LiensPageCT_bdpm.txt": "CT-1\thttps://www.has-sante.fr/jcms/p_1\r\n",
    "CIS_GENER_bdpm.txt": f"7\tIBUPROFENE 200 mg - ADVIL\t{CIS}\t0\t1\r\n",
    "CIS_CPD_bdpm.txt": f"{CIS}\tliste II\r\n\r\n",
    "CIS_InfoImportantes.txt": f"{CIS}\t2019-04-18\t2027-04-18\t<a target='_blank' title=\"t\" "
                               "href='https://ansm.sante.fr/a'>AINS et complications infectieuses graves</a>\n",
    "CIS_CIP_Dispo_Spec.txt": f"{CIS}\t\t2\tTension d'approvisionnement\t01/09/2026\t02/11/2026\t\t"
                              "https://ansm.sante.fr/d\r\n",
    "CIS_MITM.txt": f"{CIS}\tM01AE01\tADVIL\tHALEON\tHALEON\t18/12/2024\thttp://x\r\n",
}
UTF8 = {"CIS_CIP_bdpm.txt", "CIS_InfoImportantes.txt", "HAS_LiensPageCT_bdpm.txt"}
PAGE = "<p>Dernière mise à jour le 03/11/2026</p>"


class _Resp:
    status_code = 200

    def __init__(self, content=b"", text=""):
        self.content, self.text = content, text

    def raise_for_status(self):
        pass


def _servir(monkeypatch, fichiers=FICHIERS, page=PAGE):
    appels = []

    def _get(url, timeout=None, **kw):
        appels.append(url)
        if url == bdpm.PAGE:
            return _Resp(text=page)
        nom = url.rsplit("/", 1)[1]
        return _Resp(content=fichiers[nom].encode("utf-8" if nom in UTF8 else "cp1252"))

    monkeypatch.setattr(bdpm.requests, "get", _get)
    return appels


def test_encodage_windows_1252_et_octet_0x85_ne_coupe_pas_la_ligne():
    lignes = bdpm.lire_fichier(FICHIERS["CIS_HAS_SMR_bdpm.txt"].encode("cp1252"), "smr")
    assert len(lignes) == 2 and lignes[0]["libelle"] == "Le SMR est important…"


def test_ligne_au_mauvais_nombre_de_colonnes_leve():
    with pytest.raises(BdpmInvalide):
        bdpm.lire_fichier(b"123\tun\tdeux\r\n", "conditions")


def test_date_de_mise_a_jour_absente_leve(monkeypatch):
    _servir(monkeypatch, page="<p>refonte du site</p>")
    with pytest.raises(BdpmInvalide):
        BdpmClient().rechercher("advil")


def test_recherche_par_denomination_ou_substance_sans_accents(monkeypatch):
    _servir(monkeypatch)
    c = BdpmClient()
    r = c.rechercher("ibuprofene")
    assert r["total"] == 1 and r["medicaments"][0]["cis"] == CIS
    assert r["medicaments"][0]["substances"] == ["IBUPROFÈNE"]
    assert r["source"]["mise_a_jour"] == "03/11/2026" and r["source"]["licence"] == bdpm.LICENCE
    assert c.rechercher("arrete")["total"] == 1
    assert c.rechercher("arrete", commercialises=True)["total"] == 0


def test_chargement_une_fois_par_ttl(monkeypatch):
    appels = _servir(monkeypatch)
    c = BdpmClient()
    c.rechercher("advil")
    n = len(appels)
    c.fiche(CIS)
    assert len(appels) == n == len(bdpm.FICHIERS) + 1


def test_fiche_porte_les_informations_de_securite(monkeypatch):
    _servir(monkeypatch)
    f = BdpmClient().fiche(CIS)
    assert f["conditions_prescription"] == ["liste II"]
    assert [a["date_avis"] for a in f["smr"]] == ["20240101", "20200101"]
    assert f["smr"][1]["lien_avis"] == "https://www.has-sante.fr/jcms/p_1" and f["smr"][0]["lien_avis"] is None
    assert f["generiques"][0]["type"] == "princeps"
    assert f["presentations"][0]["taux_remboursement"] == "65%"
    s = f["securite"]
    assert s["informations_importantes"] == [{"debut": "2019-04-18", "fin": "2027-04-18",
                                              "texte": "AINS et complications infectieuses graves",
                                              "lien": "https://ansm.sante.fr/a"}]
    assert s["disponibilite"][0]["statut"] == "Tension d'approvisionnement"
    assert s["interet_therapeutique_majeur"] is True and s["atc"] == "M01AE01"


def test_cis_inconnu_rend_none(monkeypatch):
    _servir(monkeypatch)
    assert BdpmClient().fiche("99999999") is None


@pytest.mark.parametrize("appel,parametre", [
    (lambda c: c.rechercher("ab"), "q"),
    (lambda c: c.rechercher("advil", limit=0), "limit"),
    (lambda c: c.fiche("6863"), "cis"),
])
def test_refus_d_entree_avant_tout_telechargement(monkeypatch, appel, parametre):
    appels = _servir(monkeypatch)
    with pytest.raises(ParametreInvalide) as e:
        appel(BdpmClient())
    assert e.value.parametre == parametre and appels == []
