"""CTIS — le registre européen des essais cliniques (EMA, « Clinical Trials in the EU »).

Source : l'API qu'appelle le portail public https://euclinicaltrials.eu/ctis-public/ ,
sans authentification ni captcha (vérifié par appel le 20/11/2026) :
- `POST /ctis-public-api/search` : recherche paginée, une ligne résumée par essai ;
- `GET /ctis-public-api/retrieve/{numéro}` : le dossier complet d'un essai.

Ce n'est pas une API documentée par l'EMA : c'est celle du portail. Sa forme peut changer
sans préavis — une réponse qui ne la respecte plus lève, elle ne rend pas une liste vide.

Deux lectures :
- `rechercher(...)` : texte libre, pathologie, promoteur, produit, pays concernés, statut ;
- `essai(numero)` : un essai par son numéro EU CT (`2024-520051-24-00`) — la ligne de
  recherche (titre, phase, statut, pays) complétée par le dossier : produits, statut et
  sites du pays demandé (France par défaut), **sans les contacts nominatifs** du dossier.

Gotchas :
- la recherche rend le statut en CODE (`ctStatus`) ; son libellé vient de la table du
  portail lui-même (`STATUTS`, lue dans son code le 20/11/2026). Un code absent de la
  table sort avec `statut: None` et son code, jamais un libellé deviné ;
- les pays se filtrent par code ISO 3166 numérique (`msc`, France = 250) ;
- un numéro inconnu rend `200` et un objet vide `{}`.
"""
from __future__ import annotations

import re
from typing import Any, Optional

import requests

from ._http import DEFAULT_TIMEOUT
from .erreurs import ParametreInvalide

BASE = "https://euclinicaltrials.eu/ctis-public-api"
PAGE = "https://euclinicaltrials.eu/ctis-public/search"
PRODUCTEUR = "Agence européenne des médicaments (EMA) — CTIS"
MENTION = "Source : Clinical Trials Information System (CTIS), portail public de l'EMA, euclinicaltrials.eu."

#: Statut global d'un essai, table du portail (code → libellé anglais du portail).
STATUTS: dict[int, str] = {
    1: "Under evaluation", 2: "Authorised, recruitment pending", 3: "Authorised, recruiting",
    4: "Ongoing, recruiting", 5: "Ongoing, recruitment ended", 6: "Temporarily halted",
    7: "Suspended", 8: "Ended", 9: "Expired", 10: "Revoked", 11: "Not authorised",
    12: "Cancelled",
}
#: États concernés que le portail propose : ISO alpha-2 → (code numérique ISO 3166, son
#: `msc`, nom anglais du portail, qu'écrit aussi `countryName` dans le dossier).
PAYS: dict[str, tuple[int, str]] = {
    "AT": (40, "Austria"), "BE": (56, "Belgium"), "BG": (100, "Bulgaria"), "HR": (191, "Croatia"),
    "CY": (196, "Cyprus"), "CZ": (203, "Czechia"), "DK": (208, "Denmark"), "EE": (233, "Estonia"),
    "FI": (246, "Finland"), "FR": (250, "France"), "DE": (276, "Germany"), "GR": (300, "Greece"),
    "HU": (348, "Hungary"), "IS": (352, "Iceland"), "IE": (372, "Ireland"), "IT": (380, "Italy"),
    "LV": (428, "Latvia"), "LI": (438, "Liechtenstein"), "LT": (440, "Lithuania"),
    "LU": (442, "Luxembourg"), "MT": (470, "Malta"), "NL": (528, "Netherlands"),
    "NO": (578, "Norway"), "PL": (616, "Poland"), "PT": (620, "Portugal"), "RO": (642, "Romania"),
    "SK": (703, "Slovakia"), "SI": (705, "Slovenia"), "ES": (724, "Spain"), "SE": (752, "Sweden"),
}
NUMERO_RE = re.compile(r"^\d{4}-\d{6}-\d{2}-\d{2}$")
LIMIT_MAX = 50


def lien(numero: str) -> str:
    return f"https://euclinicaltrials.eu/ctis-public/view/{numero}"


class ReponseInattendue(RuntimeError):
    """La réponse du portail n'a plus la forme attendue (API non documentée)."""


def _ligne(r: dict) -> dict[str, Any]:
    """Une ligne de recherche du portail, réduite et nommée en français."""
    code = r.get("ctStatus")
    return {
        "numero": r.get("ctNumber"),
        "titre": r.get("ctTitle"),
        "titre_court": r.get("shortTitle"),
        "statut": STATUTS.get(code),
        "statut_code": code,
        "phase": r.get("trialPhase"),
        "conditions": r.get("conditions"),
        "domaines_therapeutiques": r.get("therapeuticAreas") or [],
        "produits": r.get("product"),
        "promoteur": r.get("sponsor"),
        "type_promoteur": r.get("sponsorType"),
        "pays": sorted({p.split(":")[0] for p in r.get("trialCountries") or []}),
        "effectif_prevu": r.get("totalNumberEnrolled"),
        "date_decision": r.get("decisionDateOverall"),
        "date_debut_ue": r.get("startDateEU"),
        "date_fin_ue": r.get("endDateEU"),
        "derniere_mise_a_jour": r.get("lastUpdated"),
        "resultats": r.get("resultsFirstReceived"),
        "lien": lien(r["ctNumber"]) if r.get("ctNumber") else None,
    }


def _dossier(d: dict, pays: str) -> dict[str, Any]:
    """Ce que le dossier complet ajoute à la ligne : produits, statut et sites du pays."""
    app = d.get("authorizedApplication") or {}
    part1 = app.get("authorizedPartI") or {}
    produits = []
    for p in part1.get("products") or []:
        info = p.get("productDictionaryInfo") or {}
        produits.append({"nom": info.get("prodName"), "substance": info.get("activeSubstanceName"),
                         "forme": info.get("pharmForm")})
    nom_pays = PAYS[pays][1]
    statut_pays, sites = None, []
    for part2 in app.get("authorizedPartsII") or []:
        msc = part2.get("mscInfo") or {}
        if (msc.get("countryName") or "").lower() != nom_pays.lower():
            continue
        statut_pays = {"statut": msc.get("trialStatus"), "date_decision": msc.get("decisionDate"),
                       "recrutement_commence": msc.get("hasRecruitmentStarted"),
                       "effectif_prevu": part2.get("recruitmentSubjectCount")}
        for s in part2.get("trialSites") or []:
            org = (s.get("organisationAddressInfo") or {})
            adr = org.get("address") or {}
            sites.append({"etablissement": (org.get("organisation") or {}).get("name"),
                          "service": s.get("departmentName"), "ville": adr.get("city"),
                          "code_postal": adr.get("postcode")})
    identifiants = (part1.get("trialDetails") or {}).get("clinicalTrialIdentifiers") or {}
    return {
        "titre_public": identifiants.get("publicTitle"),
        "statut_autorisation": d.get("ctStatus"),
        "date_publication": d.get("publishDate"),
        "produits_detail": produits,
        "pays_sites": nom_pays,
        "statut_pays": statut_pays,
        "sites_pays": sites,
    }


class CtisClient:
    """Registre européen des essais (CTIS, portail public de l'EMA). Sans clé."""

    def __init__(self, timeout=DEFAULT_TIMEOUT):
        self.timeout = timeout

    def _chercher(self, criteres: dict, page: int, limit: int) -> dict:
        corps = {"pagination": {"page": page, "size": limit},
                 "sort": {"property": "decisionDate", "direction": "DESC"},
                 "searchCriteria": criteres}
        r = requests.post(f"{BASE}/search", json=corps, timeout=self.timeout)
        r.raise_for_status()
        d = r.json()
        if not isinstance(d.get("data"), list) or "pagination" not in d:
            raise ReponseInattendue("recherche CTIS : ni `data` ni `pagination` dans la réponse")
        return d

    def rechercher(self, *, texte: Optional[str] = None, condition: Optional[str] = None,
                   promoteur: Optional[str] = None, produit: Optional[str] = None,
                   pays: Optional[list[str]] = None, statuts: Optional[list[int]] = None,
                   page: int = 1, limit: int = 20) -> dict[str, Any]:
        """Les essais qui répondent à tous les critères donnés, décision la plus récente en tête.

        `texte` : tous ces mots, n'importe où. `pays` : codes ISO alpha-2 des États
        concernés (`["FR"]`). `statuts` : codes de `STATUTS` (ex. `[3, 4]` = qui recrutent).
        Renvoie `{total, page, pages, essais}`.
        """
        if not any((texte, condition, promoteur, produit)):
            raise ParametreInvalide("texte", "au moins un critère : texte, condition, promoteur ou produit")
        if not 1 <= limit <= LIMIT_MAX:
            raise ParametreInvalide("limit", f"entre 1 et {LIMIT_MAX}")
        if page < 1:
            raise ParametreInvalide("page", "à partir de 1")
        criteres: dict[str, Any] = {}
        for cle, valeur in (("containAll", texte), ("medicalCondition", condition),
                            ("sponsor", promoteur), ("productName", produit)):
            if valeur:
                criteres[cle] = valeur.strip()
        if pays:
            inconnus = [p for p in pays if p.upper() not in PAYS]
            if inconnus:
                raise ParametreInvalide("pays", f"code ISO alpha-2 d'un État de l'EEE : {', '.join(PAYS)}")
            criteres["msc"] = [PAYS[p.upper()][0] for p in pays]
        if statuts:
            if any(s not in STATUTS for s in statuts):
                raise ParametreInvalide("statuts", "codes 1 à 12 (cf. ctis.STATUTS)")
            criteres["status"] = list(statuts)
        d = self._chercher(criteres, page, limit)
        pag = d["pagination"]
        return {"total": pag.get("totalRecords"), "page": pag.get("currentPage"),
                "pages": pag.get("totalPages"), "essais": [_ligne(r) for r in d["data"]]}

    def essai(self, numero: str, pays: str = "FR") -> Optional[dict[str, Any]]:
        """Un essai par son numéro EU CT, avec les sites du pays `pays` (ISO alpha-2).
        `None` si le registre ne le connaît pas."""
        numero = numero.strip()
        if not NUMERO_RE.match(numero):
            raise ParametreInvalide("numero", "numéro EU CT attendu, AAAA-NNNNNN-NN-NN (ex. 2024-520051-24-00)")
        if pays.upper() not in PAYS:
            raise ParametreInvalide("pays", f"code ISO alpha-2 d'un État de l'EEE : {', '.join(PAYS)}")
        r = requests.get(f"{BASE}/retrieve/{numero}", timeout=self.timeout)
        r.raise_for_status()
        dossier = r.json()
        if not dossier:
            return None
        lignes = [l for l in self._chercher({"number": numero}, 1, 1)["data"] if l.get("ctNumber") == numero]
        ligne = _ligne(lignes[0]) if lignes else {"numero": numero, "lien": lien(numero)}
        return {**ligne, **_dossier(dossier, pays.upper())}
