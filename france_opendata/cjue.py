"""CJUE — Cour de justice de l'UE (EUR-Lex / publications.europa.eu, sans auth).

~44k arrêts, ordonnances et conclusions d'AG en français. Deux endpoints :
  - liste : SPARQL `publications.europa.eu/webapi/rdf/sparql` (CELEX secteur 6,
    une requête par année) ;
  - texte : `publications.europa.eu/resource/celex/<CELEX>` en `Accept-Language: fra`,
    HTML ou XHTML selon la décision.

`iter_decisions(year)` produit des dicts au schéma `juri_decisions`
(france-opendata-service#9) : id = CELEX (`62023CJ0123`), ECLI dérivé du CELEX.
Crawl année par année, reprenable.

Adapté de `scrape_cjue.py` de justicelibre (MIT).
"""
from __future__ import annotations

import re
from typing import Any, Iterator, Optional

import requests

from .cedh import html_to_text
from .chemin import segment

SPARQL = "https://publications.europa.eu/webapi/rdf/sparql"
RESOURCE_BASE = "http://publications.europa.eu/resource/celex"
# Une année tient en une requête (1 600 décisions au plus). Pas de pagination : d'une page à
# l'autre, la source peut répondre dans un autre ordre, et des décisions manquaient à la liste.
MAX_LIGNES = 10_000
_FORMATS = "text/html, application/xhtml+xml"
FIRST_YEAR = 1954  # CECA

_SPARQL_QUERY = """
PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
SELECT DISTINCT ?celex ?date ?type WHERE {
  ?work cdm:work_has_resource-type ?rtype .
  VALUES ?rtype {
    <http://publications.europa.eu/resource/authority/resource-type/JUDG>
    <http://publications.europa.eu/resource/authority/resource-type/JUDG_GNR>
    <http://publications.europa.eu/resource/authority/resource-type/JUDG_JURINFO>
    <http://publications.europa.eu/resource/authority/resource-type/ORDER>
    <http://publications.europa.eu/resource/authority/resource-type/OPIN_AG>
  }
  ?work cdm:resource_legal_id_celex ?celex .
  ?work cdm:work_date_document ?date .
  FILTER(STRSTARTS(STR(?celex), "6"))
  FILTER(?date >= "%(date_start)s"^^xsd:date && ?date < "%(date_end)s"^^xsd:date)
  BIND(?rtype AS ?type)
}
ORDER BY DESC(?date) ?celex ?type
LIMIT %(limit)d
"""

_TYPE_LABEL = {
    "JUDG": "Arrêt", "JUDG_GNR": "Arrêt", "JUDG_JURINFO": "Arrêt",
    "ORDER": "Ordonnance", "OPIN_AG": "Conclusions de l'avocat général",
}

# Juridiction par lettre de cour de l'ECLI (C = Cour, T = Tribunal, F = TFP).
_COURT_LABEL = {
    "C": "Cour de justice de l'Union européenne",
    "T": "Tribunal de l'Union européenne",
    "F": "Tribunal de la fonction publique de l'Union européenne",
}


def _session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = "france-opendata/cjue (+https://github.com/otomata-tech/france-opendata)"
    return s


def celex_to_ecli(celex: str) -> Optional[str]:
    """Mapping CELEX → ECLI (best-effort — certains CELEX n'en ont pas de propre)."""
    m = re.match(r"^6(\d{4})([A-Z]{2})(\d{4})$", celex)
    if not m:
        return None
    year, typ, num = m.groups()
    court = {"CJ": "C", "CO": "C", "CC": "C", "TJ": "T", "TO": "T", "FC": "F"}.get(typ)
    return f"ECLI:EU:{court}:{year}:{int(num)}" if court else None


def _versions(page: str) -> list[list[str]]:
    """Adresses des fichiers d'une réponse 300, groupées par version du document."""
    versions: dict[str, list[str]] = {}
    for url in re.findall(r'href="(https?://publications\.europa\.eu/resource/cellar/[^"]+)"', page):
        versions.setdefault(url.rsplit("/", 1)[0], []).append(url)
    return list(versions.values())


def fetch_text(celex: str, sess: Optional[requests.Session] = None) -> tuple[str, str]:
    """(titre, texte brut) d'un CELEX, version française.

    Selon la décision, la source publie du HTML, du XHTML, ou plusieurs versions
    (réponse 300) : la plus longue est gardée, les autres sont abrégées. Un texte
    vide veut dire que la source n'en a pas en français (404) ; tout autre échec
    lève `requests.HTTPError`.
    """
    sess = sess or _session()
    r = sess.get(f"{RESOURCE_BASE}/{segment('celex', celex)}",
                 headers={"Accept-Language": "fra", "Accept": _FORMATS},
                 allow_redirects=True, timeout=60)
    if r.status_code == 404:
        return "", ""
    if r.status_code == 300:
        versions = _versions(r.text)
        if not versions:
            raise requests.HTTPError("CJUE : réponse 300 sans aucun fichier", response=r)
        lues = [[p for url in urls if (p := _page(sess, url))] for urls in versions]
        textes = [(pages[0][0], " ".join(t for _, t in pages)) for pages in lues if pages]
        if not textes:
            raise requests.HTTPError("CJUE : réponse 300 sans aucun texte", response=r)
        return max(textes, key=lambda v: len(v[1]))
    return _lire(r)


def _page(sess: requests.Session, url: str) -> Optional[tuple[str, str]]:
    """Un fichier d'une version ; None pour une image (logo, graphique), listée à côté du texte."""
    r = sess.get(url, headers={"Accept": _FORMATS}, timeout=60)
    if r.ok and r.headers.get("Content-Type", "").startswith("image/"):
        return None
    return _lire(r)


def _lire(r: requests.Response) -> tuple[str, str]:
    r.raise_for_status()
    if r.status_code != 200:
        raise requests.HTTPError(f"CJUE : réponse {r.status_code} inattendue", response=r)
    m = re.search(r"<title>(.*?)</title>", r.text, flags=re.I | re.DOTALL)
    return (html_to_text(m.group(1)) if m else ""), html_to_text(r.text)


def iter_decisions(year: int, sess: Optional[requests.Session] = None,
                   with_text: bool = True) -> Iterator[dict[str, Any]]:
    """Itère les décisions CJUE d'une année (métadonnées SPARQL, + texte si demandé).

    Chaque décision sort une fois ; quand la source lui donne deux dates, la plus récente reste.
    """
    sess = sess or _session()
    q = _SPARQL_QUERY % {"date_start": f"{year}-01-01", "date_end": f"{year + 1}-01-01",
                         "limit": MAX_LIGNES}
    r = sess.get(SPARQL, params={"query": q, "format": "application/sparql-results+json"},
                 timeout=120)
    r.raise_for_status()
    rows = r.json()["results"]["bindings"]
    if len(rows) >= MAX_LIGNES:
        raise RuntimeError(f"CJUE : liste {year} coupée à {MAX_LIGNES} lignes")
    vus: set[str] = set()
    for b in rows:
        celex = b["celex"]["value"]
        if celex in vus:
            continue
        vus.add(celex)
        rtype = b["type"]["value"].rsplit("/", 1)[-1]
        ecli = celex_to_ecli(celex)
        titre, texte = fetch_text(celex, sess) if with_text else ("", "")
        yield {
            "id": celex,
            "titre": titre or None,
            "juridiction": _COURT_LABEL.get((ecli or "ECLI:EU:C")[8:9], _COURT_LABEL["C"]),
            "numero": celex,
            "date_dec": b["date"]["value"][:10] or None,
            "solution": _TYPE_LABEL.get(rtype) or None,
            "formation": None,
            "ecli": ecli,
            "texte": texte,
        }
