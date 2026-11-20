"""PubMed — la littérature biomédicale indexée par la NLM, via les E-utilities NCBI, sans clé.

Source : https://eutils.ncbi.nlm.nih.gov/entrez/eutils/ — `esearch` (les PMID d'une
requête) puis `esummary` (leurs notices), en JSON.

Sans clé API, NCBI admet **3 requêtes par seconde** et par adresse : le client les espace
(`INTERVALLE`), pour tout le processus, quelle que soit l'instance qui appelle. Une
recherche coûte deux requêtes (esearch + esummary).

Deux lectures :
- `rechercher(query)` : la syntaxe PubMed telle quelle (`glioblastoma AND france[ad]`,
  `[mh]`, `[dp]`…), du plus récent au plus ancien par défaut ;
- `article(pmid)` : une notice par son PMID, `None` s'il n'existe pas.

La notice esummary ne porte pas le résumé : `EuropePmcClient.article(pmid=…)` le rend.

Gotchas (vérifiés par appel le 20/11/2026) :
- une requête que PubMed ne sait pas traiter rend `200` avec `esearchresult.ERROR` : le
  client lève `PubmedErreur`, il ne la lit pas comme « zéro résultat » ;
- un PMID inconnu rend `200` et une notice `{"error": "cannot get document summary"}`.
"""
from __future__ import annotations

import re
import threading
import time
from typing import Any, Optional

import requests

from ._http import DEFAULT_TIMEOUT
from .erreurs import ParametreInvalide

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
PAGE = "https://pubmed.ncbi.nlm.nih.gov/"
PRODUCTEUR = "U.S. National Library of Medicine (PubMed, NCBI)"
MENTION = "Source : PubMed, courtesy of the U.S. National Library of Medicine."
#: Nom d'outil que NCBI demande aux E-utilities (contact non transmis).
OUTIL = "france-opendata"
#: 3 requêtes par seconde sans clé, avec une marge.
INTERVALLE = 0.35
LIMIT_MAX = 100
TRIS = {"date": "pub_date", "pertinence": "relevance"}
PMID_RE = re.compile(r"^\d{1,9}$")

_verrou = threading.Lock()
_dernier = [0.0]


class PubmedErreur(RuntimeError):
    """PubMed a refusé ou n'a pas su traiter la requête (`ERROR` dans une réponse 200)."""


def _cadence() -> None:
    """Espace les appels de tout le processus d'au moins `INTERVALLE` secondes."""
    with _verrou:
        attente = _dernier[0] + INTERVALLE - time.monotonic()
        if attente > 0:
            time.sleep(attente)
        _dernier[0] = time.monotonic()


def lien(pmid: str) -> str:
    return f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"


def notice(r: dict) -> dict[str, Any]:
    """Une notice esummary réduite : identifiants, titre, revue, date, auteurs."""
    ids = {a.get("idtype"): a.get("value") for a in r.get("articleids") or []}
    pmid = r.get("uid")
    return {
        "pmid": pmid,
        "doi": ids.get("doi"),
        "pmcid": ids.get("pmc"),
        "titre": r.get("title"),
        "revue": r.get("fulljournalname") or r.get("source"),
        "revue_abregee": r.get("source"),
        "date": r.get("pubdate"),
        "volume": r.get("volume"),
        "numero": r.get("issue"),
        "pages": r.get("pages"),
        "types": r.get("pubtype") or [],
        "langues": r.get("lang") or [],
        "auteurs": [a.get("name") for a in r.get("authors") or [] if a.get("authtype") == "Author"],
        "lien": lien(pmid) if pmid else None,
    }


class PubmedClient:
    """PubMed par les E-utilities NCBI. Sans clé, 3 requêtes par seconde."""

    def __init__(self, timeout=DEFAULT_TIMEOUT):
        self.timeout = timeout

    def _get(self, outil: str, params: dict) -> dict:
        _cadence()
        r = requests.get(f"{EUTILS}/{outil}.fcgi", params={**params, "db": "pubmed", "retmode": "json",
                                                           "tool": OUTIL}, timeout=self.timeout)
        r.raise_for_status()
        return r.json()

    def _resumes(self, pmids: list[str]) -> dict[str, dict]:
        if not pmids:
            return {}
        res = self._get("esummary", {"id": ",".join(pmids)}).get("result") or {}
        return {u: res[u] for u in res.get("uids") or [] if u in res and "error" not in res[u]}

    def rechercher(self, query: str, limit: int = 20, offset: int = 0, tri: str = "date") -> dict[str, Any]:
        """Les notices qui répondent à `query` (syntaxe PubMed). Renvoie
        `{total, offset, traduction, articles}` ; `traduction` = la requête telle que
        PubMed l'a comprise (termes MeSH ajoutés)."""
        query = query.strip()
        if len(query) < 2:
            raise ParametreInvalide("query", "au moins 2 caractères")
        if not 1 <= limit <= LIMIT_MAX:
            raise ParametreInvalide("limit", f"entre 1 et {LIMIT_MAX}")
        if offset < 0:
            raise ParametreInvalide("offset", "positif ou nul")
        if tri not in TRIS:
            raise ParametreInvalide("tri", f"parmi {', '.join(TRIS)}")
        es = self._get("esearch", {"term": query, "retmax": limit, "retstart": offset,
                                   "sort": TRIS[tri]}).get("esearchresult") or {}
        if "ERROR" in es:
            raise PubmedErreur(f"PubMed n'a pas traité la requête : {es['ERROR']}")
        pmids = es.get("idlist") or []
        resumes = self._resumes(pmids)
        return {"total": int(es.get("count") or 0), "offset": offset,
                "traduction": es.get("querytranslation"),
                "articles": [notice(resumes[p]) for p in pmids if p in resumes]}

    def article(self, pmid: str) -> Optional[dict[str, Any]]:
        """Une notice par son PMID ; `None` si PubMed ne la connaît pas."""
        pmid = pmid.strip()
        if not PMID_RE.match(pmid):
            raise ParametreInvalide("pmid", "identifiant PubMed, 1 à 9 chiffres")
        r = self._resumes([pmid]).get(pmid)
        return notice(r) if r else None
