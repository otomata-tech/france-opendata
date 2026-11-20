"""ClinicalTrials.gov — le registre américain des essais cliniques (NLM), API v2, sans clé.

Source : https://clinicaltrials.gov/api/v2/studies (recherche) et
`/studies/{NCT}` (fiche). Le registre couvre le monde entier : un essai mené en France
y figure dès que son promoteur l'y a déclaré (obligatoire pour les essais sous IND/FDA,
courant pour les promoteurs académiques).

Deux lectures, sorties compactées (`compacter`) :
- `rechercher(...)` : par pathologie, intervention, promoteur, pays des sites, statut ;
  pagination par `page_token` (le `page_suivante` de la page précédente) ;
- `essai(nct)` : un essai par son identifiant `NCT` + 8 chiffres, `None` s'il n'existe pas.

Les sites rendus sont ceux du pays demandé (France par défaut), **sans les contacts
nominatifs** que le registre publie (nom, téléphone, courriel d'investigateur) : la
fiche donne l'établissement, la ville et le statut de recrutement du site.

Gotchas (vérifiés par appel le 20/11/2026) :
- un identifiant mal formé rend `400` ; un identifiant bien formé et inconnu, `404` ;
- un statut hors vocabulaire rend `400` : `STATUTS` le refuse avant l'appel ;
- le filtre de pays passe par `filter.advanced=AREA[LocationCountry]…` : `query.locn`
  cherche le mot partout dans l'adresse (« France » trouve aussi « Île-de-France »).
"""
from __future__ import annotations

import re
from typing import Any, Optional

import requests

from ._http import DEFAULT_TIMEOUT
from .erreurs import ParametreInvalide

API = "https://clinicaltrials.gov/api/v2/studies"
PAGE = "https://clinicaltrials.gov/"
PRODUCTEUR = "U.S. National Library of Medicine (ClinicalTrials.gov)"
MENTION = "Source : ClinicalTrials.gov (U.S. National Library of Medicine), API v2."

#: Statuts acceptés par l'API (`/studies/enums`, type `Status`, lu le 20/11/2026).
STATUTS = frozenset({
    "ACTIVE_NOT_RECRUITING", "COMPLETED", "ENROLLING_BY_INVITATION", "NOT_YET_RECRUITING",
    "RECRUITING", "SUSPENDED", "TERMINATED", "WITHDRAWN", "AVAILABLE", "NO_LONGER_AVAILABLE",
    "TEMPORARILY_NOT_AVAILABLE", "APPROVED_FOR_MARKETING", "WITHHELD", "UNKNOWN",
})
NCT_RE = re.compile(r"^NCT\d{8}$")
#: Un nom de pays tel que le registre l'écrit (« France », « United States »).
_PAYS_RE = re.compile(r"^[A-Za-z][A-Za-z .'-]{1,59}$")
LIMIT_MAX = 50


def lien(nct: str) -> str:
    return f"https://clinicaltrials.gov/study/{nct}"


def _date(struct: Optional[dict]) -> Optional[dict]:
    """`{date, type}` du registre → `{date, estimee}` (`type` = ACTUAL | ESTIMATED)."""
    if not struct or not struct.get("date"):
        return None
    return {"date": struct["date"], "estimee": struct.get("type") == "ESTIMATED"}


def compacter(study: dict, pays: str = "France", sites_detail: bool = True) -> dict[str, Any]:
    """Un essai du registre réduit à ce qu'on lit d'un coup d'œil.

    `sites_detail=False` (recherche) ne rend que le nombre de sites du pays et leurs villes ;
    `True` (fiche) rend chaque site (établissement, ville, code postal, statut), jamais ses
    contacts nominatifs.
    """
    p = study.get("protocolSection") or {}
    ident = p.get("identificationModule") or {}
    statut = p.get("statusModule") or {}
    design = p.get("designModule") or {}
    sponsors = p.get("sponsorCollaboratorsModule") or {}
    nct = ident.get("nctId")
    sites = [s for s in (p.get("contactsLocationsModule") or {}).get("locations") or []
             if (s.get("country") or "").lower() == pays.lower()]
    out: dict[str, Any] = {
        "nct": nct,
        "titre": ident.get("briefTitle"),
        "titre_officiel": ident.get("officialTitle"),
        "acronyme": ident.get("acronym"),
        "statut": statut.get("overallStatus"),
        "type": design.get("studyType"),
        "phases": design.get("phases") or [],
        "effectif": (design.get("enrollmentInfo") or {}).get("count"),
        "promoteur": (sponsors.get("leadSponsor") or {}).get("name"),
        "collaborateurs": [c.get("name") for c in sponsors.get("collaborators") or []],
        "conditions": (p.get("conditionsModule") or {}).get("conditions") or [],
        "interventions": [{"type": i.get("type"), "nom": i.get("name")}
                          for i in (p.get("armsInterventionsModule") or {}).get("interventions") or []],
        "dates": {
            "debut": _date(statut.get("startDateStruct")),
            "fin_principale": _date(statut.get("primaryCompletionDateStruct")),
            "fin": _date(statut.get("completionDateStruct")),
            "premiere_publication": _date(statut.get("studyFirstPostDateStruct")),
            "derniere_mise_a_jour": _date(statut.get("lastUpdatePostDateStruct")),
        },
        "a_des_resultats": bool(study.get("hasResults")),
        "pays_sites": pays,
        "nb_sites_pays": len(sites),
        "lien": lien(nct) if nct else None,
    }
    if sites_detail:
        out["sites_pays"] = [{"etablissement": s.get("facility"), "ville": s.get("city"),
                              "code_postal": s.get("zip"), "statut": s.get("status")} for s in sites]
        out["resume"] = (p.get("descriptionModule") or {}).get("briefSummary")
    else:
        out["villes_pays"] = sorted({s["city"] for s in sites if s.get("city")})
    return out


class ClinicalTrialsClient:
    """Registre ClinicalTrials.gov (API v2). Sans clé."""

    def __init__(self, timeout=DEFAULT_TIMEOUT):
        self.timeout = timeout

    def rechercher(self, *, condition: Optional[str] = None, intervention: Optional[str] = None,
                   promoteur: Optional[str] = None, terme: Optional[str] = None,
                   pays: Optional[str] = "France", statuts: Optional[list[str]] = None,
                   limit: int = 20, page_token: Optional[str] = None) -> dict[str, Any]:
        """Les essais qui répondent à tous les critères donnés.

        `pays` filtre sur le pays d'au moins un site (`None` = monde entier) et choisit les
        sites rendus. `statuts` : vocabulaire du registre (`STATUTS`, ex. `RECRUITING`).
        Renvoie `{total, essais, page_suivante}` ; `page_suivante` se repasse en
        `page_token`, `None` à la dernière page.
        """
        if not any((condition, intervention, promoteur, terme)):
            raise ParametreInvalide("condition", "au moins un critère : condition, intervention, promoteur ou terme")
        if not 1 <= limit <= LIMIT_MAX:
            raise ParametreInvalide("limit", f"entre 1 et {LIMIT_MAX}")
        params: dict[str, Any] = {"pageSize": limit, "countTotal": "true"}
        for cle, valeur in (("query.cond", condition), ("query.intr", intervention),
                            ("query.spons", promoteur), ("query.term", terme)):
            if valeur:
                params[cle] = valeur.strip()
        if pays:
            if not _PAYS_RE.match(pays):
                raise ParametreInvalide("pays", "nom de pays en anglais, tel que le registre l'écrit (ex. France)")
            params["filter.advanced"] = f"AREA[LocationCountry]{pays}"
        if statuts:
            inconnus = [s for s in statuts if s not in STATUTS]
            if inconnus:
                raise ParametreInvalide("statuts", f"hors vocabulaire du registre : {', '.join(sorted(STATUTS))}")
            params["filter.overallStatus"] = ",".join(statuts)
        if page_token:
            params["pageToken"] = page_token
        r = requests.get(API, params=params, timeout=self.timeout)
        r.raise_for_status()
        d = r.json()
        return {
            "total": d.get("totalCount"),
            "essais": [compacter(s, pays or "France", sites_detail=False) for s in d.get("studies") or []],
            "page_suivante": d.get("nextPageToken"),
        }

    def essai(self, nct: str, pays: str = "France") -> Optional[dict[str, Any]]:
        """Un essai par son identifiant (`NCT01234567`), sites du pays `pays` en détail.
        `None` si le registre ne le connaît pas."""
        nct = nct.strip().upper()
        if not NCT_RE.match(nct):
            raise ParametreInvalide("nct", "identifiant NCT suivi de 8 chiffres (ex. NCT03958240)")
        r = requests.get(f"{API}/{nct}", timeout=self.timeout)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return compacter(r.json(), pays, sites_detail=True)
