"""BDPM — base de données publique des médicaments (ANSM, HAS, Assurance maladie).

Source : les fichiers de https://base-donnees-publique.medicaments.gouv.fr/telechargement ,
sans clé, texte tabulé sans en-tête (format : « Contenu et format des fichiers
téléchargeables dans la BDM », v5 du 13/10/2026). Mise à jour mensuelle, sauf les
informations importantes, générées à chaque téléchargement.

Licence : Licence Ouverte v1.0 (Etalab), document `licence_bdpm.pdf` lié depuis la page
de téléchargement, lus le 20/11/2026. La page impose en plus de **ne pas altérer les
données**, de citer la source (la BDPM, son URL) **et la date de mise à jour** de la base :
le client la lit sur la page (`mise_a_jour`) et la rend avec chaque réponse.

Le client télécharge les fichiers au premier appel (~30 Mo) et les garde en mémoire
(TTL 24 h, comme `aides`). Deux lectures :
- `rechercher(q)` : par dénomination ou par substance active (tous les mots, sans
  accents ni casse) ;
- `fiche(cis)` : un médicament par son code CIS, avec sa composition, ses présentations
  (prix, remboursement), ses avis SMR/ASMR de la HAS, ses conditions de prescription,
  et ses **informations de sécurité** : informations importantes de l'ANSM, ruptures et
  tensions d'approvisionnement, statut de médicament d'intérêt thérapeutique majeur.

Gotchas (vérifiés le 20/11/2026) :
- les fichiers n'ont pas tous le même encodage : `CIS_CIP_bdpm.txt`,
  `CIS_InfoImportantes.txt` sont en UTF-8, les autres en Windows-1252. `_decoder` essaie
  l'UTF-8 strict puis le Windows-1252 strict : un octet que ni l'un ni l'autre ne lit lève ;
- les avis SMR contiennent l'octet 0x85 (« … » en Windows-1252) : on coupe les lignes
  sur `\\n` seulement — `str.splitlines()` y couperait aussi ;
- le format annonce des dates JJ/MM/AAAA pour les informations importantes, le fichier
  les porte en AAAA-MM-JJ : elles sont rendues telles que lues ;
- un fichier dont une ligne n'a pas le nombre de colonnes du format lève
  `BdpmInvalide` : une colonne décalée servirait un prix sous le nom d'un taux.
"""
from __future__ import annotations

import html
import re
import time
import unicodedata
from typing import Any, Optional

import requests

from ._http import DEFAULT_TIMEOUT
from .erreurs import ParametreInvalide

BASE = "https://base-donnees-publique.medicaments.gouv.fr"
PAGE = f"{BASE}/telechargement"
LICENCE = "Licence Ouverte v1.0 (Etalab)"
PRODUCTEUR = "ANSM, HAS et Assurance maladie — base de données publique des médicaments"
DEFAULT_TTL = 24 * 3600
LIMIT_MAX = 50
CIS_RE = re.compile(r"^\d{8}$")

#: Fichier → (chemin de téléchargement, colonnes du format).
FICHIERS: dict[str, tuple[str, tuple[str, ...]]] = {
    "specialites": ("download/file/CIS_bdpm.txt", (
        "cis", "denomination", "forme", "voies", "statut_amm", "procedure_amm",
        "commercialisation", "date_amm", "statut_bdm", "autorisation_europeenne",
        "titulaires", "surveillance_renforcee")),
    "presentations": ("download/file/CIS_CIP_bdpm.txt", (
        "cis", "cip7", "libelle", "statut", "commercialisation", "date_commercialisation",
        "cip13", "agrement_collectivites", "taux_remboursement", "prix", "prix_public",
        "honoraires", "indications_remboursement")),
    "compositions": ("download/file/CIS_COMPO_bdpm.txt", (
        "cis", "element", "code_substance", "substance", "dosage", "reference_dosage",
        "nature", "liaison")),
    "smr": ("download/file/CIS_HAS_SMR_bdpm.txt", (
        "cis", "dossier_has", "motif", "date_avis", "valeur", "libelle")),
    "asmr": ("download/file/CIS_HAS_ASMR_bdpm.txt", (
        "cis", "dossier_has", "motif", "date_avis", "valeur", "libelle")),
    "liens_ct": ("download/file/HAS_LiensPageCT_bdpm.txt", ("dossier_has", "lien")),
    "generiques": ("download/file/CIS_GENER_bdpm.txt", (
        "groupe", "libelle_groupe", "cis", "type", "tri")),
    "conditions": ("download/file/CIS_CPD_bdpm.txt", ("cis", "condition")),
    "infos_importantes": ("download/CIS_InfoImportantes.txt", ("cis", "debut", "fin", "texte")),
    "disponibilite": ("download/file/CIS_CIP_Dispo_Spec.txt", (
        "cis", "cip13", "code_statut", "statut", "debut", "mise_a_jour", "remise_a_disposition",
        "lien")),
    "mitm": ("download/file/CIS_MITM.txt", (
        "cis", "atc", "denomination", "titulaire", "exploitant", "date_publication", "lien_bdpm")),
}
#: Type de générique (format, § 3.7).
TYPES_GENERIQUE = {"0": "princeps", "1": "générique", "2": "générique par complémentarité posologique",
                   "4": "générique substituable"}
_MAJ_RE = re.compile(r"Derni[eè]re mise [àa] jour le (\d{2}/\d{2}/\d{4})")
_LIEN_RE = re.compile(r"href=['\"]([^'\"]+)['\"][^>]*>(.*?)</a>", re.S)


class BdpmInvalide(RuntimeError):
    """Un fichier ou la page de la BDPM n'a plus la forme du format publié."""


def _normaliser(texte: str) -> str:
    return unicodedata.normalize("NFD", (texte or "").lower()).encode("ascii", "ignore").decode()


def _decoder(contenu: bytes, nom: str) -> str:
    try:
        return contenu.decode("utf-8")
    except UnicodeDecodeError:
        try:
            return contenu.decode("cp1252")
        except UnicodeDecodeError as e:
            raise BdpmInvalide(f"{nom} : ni UTF-8 ni Windows-1252 ({e})") from e


def lire_fichier(contenu: bytes, nom: str) -> list[dict[str, str]]:
    """Les lignes d'un fichier BDPM, nommées selon `FICHIERS[nom]`. Lève `BdpmInvalide`
    sur une ligne qui n'a pas le nombre de colonnes du format."""
    colonnes = FICHIERS[nom][1]
    lignes = []
    for n, brute in enumerate(_decoder(contenu, nom).split("\n"), 1):
        brute = brute.rstrip("\r")
        if not brute.strip():
            continue
        valeurs = brute.split("\t")
        if len(valeurs) != len(colonnes):
            raise BdpmInvalide(f"{nom}, ligne {n} : {len(valeurs)} colonnes, le format en compte {len(colonnes)}")
        lignes.append({c: v.strip() for c, v in zip(colonnes, valeurs)})
    return lignes


def mise_a_jour(page_html: str) -> str:
    """La date de mise à jour de la base, lue sur la page de téléchargement (JJ/MM/AAAA)."""
    m = _MAJ_RE.search(page_html)
    if not m:
        raise BdpmInvalide("date de mise à jour introuvable sur la page de téléchargement")
    return m.group(1)


def info_importante(ligne: dict) -> dict[str, Any]:
    """Une information importante : le texte du lien HTML et son adresse, séparés."""
    m = _LIEN_RE.search(ligne["texte"])
    texte = html.unescape(re.sub(r"<[^>]+>", "", m.group(2) if m else ligne["texte"])).strip()
    return {"debut": ligne["debut"] or None, "fin": ligne["fin"] or None, "texte": texte,
            "lien": html.unescape(m.group(1)) if m else None}


class BdpmClient:
    """Base de données publique des médicaments, en mémoire (TTL 24 h). Sans clé."""

    def __init__(self, ttl: int = DEFAULT_TTL, timeout=(DEFAULT_TIMEOUT[0], 120)):
        self.ttl = ttl
        self.timeout = timeout
        self._charge_le: float = 0.0
        self._mise_a_jour: Optional[str] = None
        self._par_cis: dict[str, dict[str, list]] = {}
        self._specialites: dict[str, dict] = {}
        self._liens_ct: dict[str, str] = {}
        self._index: list[tuple[str, str]] = []

    # --- chargement -------------------------------------------------------------

    def _telecharger(self, chemin: str) -> bytes:
        r = requests.get(f"{BASE}/{chemin}", timeout=self.timeout)
        r.raise_for_status()
        return r.content

    def _charger(self) -> None:
        if self._specialites and time.time() - self._charge_le < self.ttl:
            return
        page = requests.get(PAGE, timeout=self.timeout)
        page.raise_for_status()
        maj = mise_a_jour(page.text)
        tables = {nom: lire_fichier(self._telecharger(chemin), nom) for nom, (chemin, _) in FICHIERS.items()}
        specialites = {l["cis"]: l for l in tables["specialites"]}
        par_cis: dict[str, dict[str, list]] = {}
        for nom, lignes in tables.items():
            if nom in ("specialites", "liens_ct"):
                continue
            for l in lignes:
                par_cis.setdefault(l["cis"], {}).setdefault(nom, []).append(l)
        substances: dict[str, set[str]] = {}
        for l in tables["compositions"]:
            substances.setdefault(l["cis"], set()).add(l["substance"])
        self._index = [(cis, _normaliser(f"{s['denomination']} {' '.join(substances.get(cis, ()))}"))
                       for cis, s in specialites.items()]
        self._liens_ct = {l["dossier_has"]: l["lien"] for l in tables["liens_ct"]}
        self._specialites, self._par_cis, self._mise_a_jour = specialites, par_cis, maj
        self._charge_le = time.time()

    @property
    def source(self) -> dict[str, Any]:
        """La mention que la licence impose : la base, son URL, sa date de mise à jour."""
        return {"producteur": PRODUCTEUR, "licence": LICENCE, "page": PAGE,
                "mise_a_jour": self._mise_a_jour}

    # --- lecture -----------------------------------------------------------------

    def _resume(self, cis: str) -> dict[str, Any]:
        s = self._specialites[cis]
        compo = self._par_cis.get(cis, {}).get("compositions", [])
        return {"cis": cis, "denomination": s["denomination"], "forme": s["forme"],
                "voies": [v for v in s["voies"].split(";") if v],
                "substances": sorted({c["substance"] for c in compo if c["nature"] == "SA"}),
                "titulaires": [t.strip() for t in s["titulaires"].split(";") if t.strip()],
                "statut_amm": s["statut_amm"], "commercialisation": s["commercialisation"],
                "alerte": s["statut_bdm"] or None,
                "lien": f"{BASE}/medicament/{cis}/extrait"}

    def rechercher(self, q: str, limit: int = 20, commercialises: bool = False) -> dict[str, Any]:
        """Les médicaments dont la dénomination ou une substance porte tous les mots de `q`.

        `commercialises=True` écarte ceux dont la commercialisation est arrêtée. Renvoie
        `{total, medicaments, source}` (`total` au-delà de `limit`).
        """
        mots = _normaliser(q).split()
        if not mots or len("".join(mots)) < 3:
            raise ParametreInvalide("q", "au moins 3 caractères : dénomination ou substance")
        if not 1 <= limit <= LIMIT_MAX:
            raise ParametreInvalide("limit", f"entre 1 et {LIMIT_MAX}")
        self._charger()
        trouves = [cis for cis, texte in self._index if all(m in texte for m in mots)
                   and (not commercialises or self._specialites[cis]["commercialisation"] == "Commercialisée")]
        return {"total": len(trouves), "medicaments": [self._resume(c) for c in trouves[:limit]],
                "source": self.source}

    def fiche(self, cis: str) -> Optional[dict[str, Any]]:
        """Un médicament par son code CIS (8 chiffres), avec ses informations de sécurité.
        `None` si la base ne le porte pas."""
        cis = cis.strip()
        if not CIS_RE.match(cis):
            raise ParametreInvalide("cis", "code CIS, 8 chiffres")
        self._charger()
        if cis not in self._specialites:
            return None
        s, liees = self._specialites[cis], self._par_cis.get(cis, {})

        def avis(nom: str) -> list[dict]:
            return sorted(({**{k: v for k, v in a.items() if k != "cis"},
                            "lien_avis": self._liens_ct.get(a["dossier_has"])} for a in liees.get(nom, [])),
                          key=lambda a: a["date_avis"], reverse=True)

        return {
            **self._resume(cis),
            "date_amm": s["date_amm"],
            "procedure_amm": s["procedure_amm"],
            "autorisation_europeenne": s["autorisation_europeenne"] or None,
            "surveillance_renforcee": s["surveillance_renforcee"] == "Oui",
            "composition": [{k: v for k, v in c.items() if k != "cis"} for c in liees.get("compositions", [])],
            "presentations": [{k: v for k, v in p.items() if k != "cis"} for p in liees.get("presentations", [])],
            "conditions_prescription": [c["condition"] for c in liees.get("conditions", [])],
            "smr": avis("smr"),
            "asmr": avis("asmr"),
            "generiques": [{"groupe": g["groupe"], "libelle": g["libelle_groupe"],
                            "type": TYPES_GENERIQUE.get(g["type"]), "type_code": g["type"]}
                           for g in liees.get("generiques", [])],
            "securite": {
                "informations_importantes": [info_importante(i) for i in liees.get("infos_importantes", [])],
                "disponibilite": [{k: v for k, v in d.items() if k != "cis"} for d in liees.get("disponibilite", [])],
                "interet_therapeutique_majeur": bool(liees.get("mitm")),
                "atc": (liees.get("mitm") or [{}])[0].get("atc"),
            },
            "source": self.source,
        }
