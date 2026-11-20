"""Europe PMC — la littérature biomédicale (PubMed, PMC, prépublications, brevets…), EMBL-EBI.

Source : https://www.ebi.ac.uk/europepmc/webservices/rest/search , sans clé.

Deux lectures :
- `rechercher(query)` : la syntaxe Europe PMC (`glioblastoma AND AFF:"France"`,
  `AUTH:`, `PUB_YEAR:`…) ; pagination par curseur (`curseur` = le `curseur_suivant` de la
  page précédente) ;
- `article(pmid=… | doi=…)` : une notice complète, **résumé compris**, et les liens vers
  le texte intégral que le service connaît (accès libre ou abonnement, dit par lien).

Gotchas (vérifiés par appel le 20/11/2026) :
- une requête mal formée (`((`) rend `200` et zéro résultat, comme une requête sans
  réponse : rien ne permet de les distinguer côté client ;
- l'identifiant d'une notice PubMed est son PMID (`base` = `MED`, champ `source` de l'API) ; une prépublication
  porte un identifiant `PPR…`.
"""
from __future__ import annotations

import re
from typing import Any, Optional

import requests

from ._http import DEFAULT_TIMEOUT
from .erreurs import ParametreInvalide

API = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
PAGE = "https://europepmc.org/"
PRODUCTEUR = "Europe PMC (EMBL-EBI)"
MENTION = "Source : Europe PMC (europepmc.org), EMBL-EBI."
LIMIT_MAX = 100
PMID_RE = re.compile(r"^\d{1,9}$")
DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")


def lien(r: dict) -> Optional[str]:
    if r.get("source") and r.get("id"):
        return f"https://europepmc.org/article/{r['source']}/{r['id']}"
    return None


def notice(r: dict, complete: bool = False) -> dict[str, Any]:
    """Une notice Europe PMC réduite ; `complete` ajoute le résumé et les liens de texte
    intégral (réponse `resultType=core`)."""
    revue = (r.get("journalInfo") or {}).get("journal") or {}
    out: dict[str, Any] = {
        "id": r.get("id"),
        "base": r.get("source"),
        "pmid": r.get("pmid"),
        "pmcid": r.get("pmcid"),
        "doi": r.get("doi"),
        "titre": r.get("title"),
        "auteurs": r.get("authorString"),
        "revue": r.get("journalTitle") or revue.get("title"),
        "annee": r.get("pubYear"),
        "date_publication": r.get("firstPublicationDate"),
        "acces_libre": r.get("isOpenAccess") == "Y",
        "citations": r.get("citedByCount"),
        "lien": lien(r),
    }
    if complete:
        out["resume"] = r.get("abstractText")
        out["affiliation"] = r.get("affiliation")
        out["langue"] = r.get("language")
        out["types"] = (r.get("pubTypeList") or {}).get("pubType") or []
        out["mots_cles"] = (r.get("keywordList") or {}).get("keyword") or []
        out["textes_integraux"] = [
            {"acces": u.get("availability"), "format": u.get("documentStyle"),
             "site": u.get("site"), "url": u.get("url")}
            for u in (r.get("fullTextUrlList") or {}).get("fullTextUrl") or []]
    return out


class EuropePmcClient:
    """Europe PMC, API REST de recherche. Sans clé."""

    def __init__(self, timeout=DEFAULT_TIMEOUT):
        self.timeout = timeout

    def _search(self, params: dict) -> dict:
        r = requests.get(API, params={**params, "format": "json"}, timeout=self.timeout)
        r.raise_for_status()
        return r.json()

    def rechercher(self, query: str, limit: int = 20, curseur: Optional[str] = None) -> dict[str, Any]:
        """Les notices qui répondent à `query`. Renvoie `{total, articles, curseur_suivant}`,
        `curseur_suivant` = `None` à la dernière page."""
        query = query.strip()
        if len(query) < 2:
            raise ParametreInvalide("query", "au moins 2 caractères")
        if not 1 <= limit <= LIMIT_MAX:
            raise ParametreInvalide("limit", f"entre 1 et {LIMIT_MAX}")
        d = self._search({"query": query, "pageSize": limit, "resultType": "lite",
                          "cursorMark": curseur or "*"})
        articles = [notice(r) for r in (d.get("resultList") or {}).get("result") or []]
        suivant = d.get("nextCursorMark")
        # Le curseur suivant d'une dernière page est le curseur courant : pas de page après.
        return {"total": d.get("hitCount"), "articles": articles,
                "curseur_suivant": suivant if articles and suivant != (curseur or "*") else None}

    def article(self, pmid: Optional[str] = None, doi: Optional[str] = None) -> Optional[dict[str, Any]]:
        """Une notice complète par PMID ou par DOI (un seul des deux) ; `None` si Europe
        PMC ne la connaît pas."""
        if bool(pmid) == bool(doi):
            raise ParametreInvalide("pmid", "un PMID ou un DOI, l'un des deux")
        if pmid:
            pmid = pmid.strip()
            if not PMID_RE.match(pmid):
                raise ParametreInvalide("pmid", "identifiant PubMed, 1 à 9 chiffres")
            query = f"EXT_ID:{pmid} AND SRC:MED"
        else:
            doi = doi.strip()
            if not DOI_RE.match(doi) or '"' in doi:
                raise ParametreInvalide("doi", "DOI attendu, 10.xxxx/… (ex. 10.1056/NEJMoa2001017)")
            query = f'DOI:"{doi}"'
        resultats = (self._search({"query": query, "resultType": "core", "pageSize": 2})
                     .get("resultList") or {}).get("result") or []
        if pmid:
            resultats = [r for r in resultats if r.get("pmid") == pmid]
        else:
            resultats = [r for r in resultats if (r.get("doi") or "").lower() == doi.lower()]
        return notice(resultats[0], complete=True) if resultats else None
