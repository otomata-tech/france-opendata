"""Licences entrepreneurs de spectacles vivants (LES) — open data.

Source : ministère de la Culture, jeu `5fc9b4729dbf684fecb13bae` de data.gouv.fr (Licence
Ouverte v2.0), un CSV d'environ 30 Mo mis à jour chaque jour. ~120k récépissés depuis 2020,
dont ~63k valides (renouvelés tous les 5 ans).

Le portail Opendatasoft du ministère (data.culture.gouv.fr) n'existe plus : constaté le
22/12/2026, il renvoie toute adresse vers la page d'accueil de culture.data.gouv.fr, qui n'a
pas d'API. L'API tabulaire de data.gouv.fr ne suffit pas à le remplacer : elle ne filtre ni
par préfixe ni par alternative, or 72 % des récépissés « 90.01Z » portent un libellé derrière
le code. Le fichier est donc chargé dans une base SQLite temporaire, gardée `TTL_S` secondes
par processus.

Champs : numero_recepisse, date_validite, date_depot_dossier, statut_recepisse,
  categorie (1/2/3), type_declaration, type_declarant, raison_sociale,
  code_postal_siret, siren_siret (9 ou 14 chars), nom_lieu, code_postal_lieu,
  code_naf_ape, geoloc_cp_siret ({lon, lat}), region_siret, departement_siret,
  date_expire_licence, date_retrait_licence.

Gotchas (vérifiés sur le fichier) :
- statut_recepisse sensible à la casse : "Valide", pas "valide".
- code_naf_ape est une saisie libre : "90.01Z", "90.01Z - Arts du spectacle vivant" et
  "9001Z" coexistent → le filtre NAF est un préfixe, avec et sans point.
- siren_siret polymorphe : SIRET 14 chars (personne morale) ou SIREN 9 chars
  (personne physique). Slicer [:9] avant pivot vers Recherche Entreprises.
"""
from __future__ import annotations

import csv
import sqlite3
import threading
import time
from typing import Any, Iterable, Iterator, Optional
from urllib.parse import urlencode

import requests

from ._http import DEFAULT_TIMEOUT
from .erreurs import ParametreInvalide

RESSOURCE = "fb6c3b2e-da8c-4e69-a719-6a96329e4cb2"
# Adresse stable de la ressource : elle redirige vers le fichier du jour.
FICHIER_URL = f"https://www.data.gouv.fr/api/1/datasets/r/{RESSOURCE}"
EXPORT_URL = f"https://tabular-api.data.gouv.fr/api/resources/{RESSOURCE}/data"
EXPORT_FORMATS = ("csv", "json")
EXPORT_MAX = 50_000  # au-delà, l'API tabulaire répond 403
TTL_S = 24 * 3600
# Le fichier a ~120 000 lignes : bien en dessous, il est tronqué et compterait faux.
LIGNES_MIN = 50_000

CHAMPS = (
    "numero_recepisse", "date_validite", "date_depot_dossier", "statut_recepisse",
    "categorie", "type_declaration", "type_declarant", "raison_sociale",
    "code_postal_siret", "siren_siret", "nom_lieu", "code_postal_lieu", "code_naf_ape",
    "geoloc_cp_siret", "region_siret", "departement_siret", "date_expire_licence",
    "date_retrait_licence",
)
STATUS_VALUES = {"Valide", "Invalide", "Expiré", "Invalidé", "En instruction"}
CATEGORIES = {"1", "2", "3"}


class FichierInattendu(RuntimeError):
    """Le fichier publié n'a plus la forme attendue (colonnes, volume)."""


def _telecharger() -> Iterator[str]:
    with requests.get(FICHIER_URL, timeout=DEFAULT_TIMEOUT, stream=True) as resp:
        resp.raise_for_status()
        resp.encoding = "utf-8"
        yield from resp.iter_lines(chunk_size=1 << 16, decode_unicode=True)


def charger(lignes: Iterable[str], lignes_min: int = LIGNES_MIN) -> sqlite3.Connection:
    """Une base SQLite temporaire à partir des lignes du CSV. Lève `FichierInattendu`
    plutôt que de servir un fichier amputé."""
    # Les fins de ligne rendues à csv : un champ entre guillemets peut en contenir.
    source = (ligne + "\n" for ligne in lignes)
    premiere = next(source, "")
    separateur = ";" if premiere.count(";") > premiere.count(",") else ","
    entete = next(csv.reader([premiere.lstrip("\ufeff")], delimiter=separateur), [])
    manquants = [c for c in CHAMPS if c not in entete]
    if manquants:
        raise FichierInattendu(f"colonnes absentes du fichier LES : {', '.join(manquants)}")
    rangs = [entete.index(c) for c in CHAMPS]
    # "" = base temporaire de SQLite : elle déborde sur disque au lieu de rester en mémoire.
    base = sqlite3.connect("", check_same_thread=False)
    base.execute(f"CREATE TABLE les ({', '.join(f'{c} TEXT' for c in CHAMPS)})")
    base.executemany(
        f"INSERT INTO les VALUES ({', '.join('?' * len(CHAMPS))})",
        ([r[i] or None for i in rangs] for r in csv.reader(source, delimiter=separateur) if r))
    base.commit()
    total = base.execute("SELECT count(*) FROM les").fetchone()[0]
    if total < lignes_min:
        base.close()
        raise FichierInattendu(f"fichier LES tronqué : {total} lignes")
    return base


def _champ(parametre: str, nom: str) -> str:
    """Un nom de colonne connu : il entre dans le SQL, jamais une valeur libre."""
    if nom not in CHAMPS:
        raise ParametreInvalide(parametre, f"champ inconnu ; attendu l'un de {', '.join(CHAMPS)}")
    return nom


def _tri(order_by: str) -> str:
    nom, _, sens = order_by.strip().partition(" ")
    sens = sens.strip().lower() or "asc"
    if sens not in ("asc", "desc"):
        raise ParametreInvalide("order_by", "attendu « champ asc » ou « champ desc »")
    # rowid départage les ex aequo : sans lui, une pagination peut répéter ou sauter.
    return f"{_champ('order_by', nom)} {sens}, rowid"


def _like(texte: str) -> str:
    return texte.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _formes_naf(naf: str) -> tuple[str, str]:
    """« 90.01Z » ou « 9001Z » → les deux écritures, sans et avec point."""
    nu = naf.strip().upper().replace(".", "")
    return nu, (f"{nu[:2]}.{nu[2:]}" if len(nu) >= 3 else nu)


def _filtres(
    *,
    status: Optional[str] = None,
    categorie: Optional[str] = None,
    naf: Optional[str] = None,
    region: Optional[str] = None,
    departement: Optional[str] = None,
    code_postal: Optional[str] = None,
    siren: Optional[str] = None,
    type_declarant_like: Optional[str] = None,
    deposited_since: Optional[str] = None,
) -> tuple[str, list[str]]:
    clauses: list[str] = []
    valeurs: list[str] = []

    def ajoute(clause: str, *v: str) -> None:
        clauses.append(clause)
        valeurs.extend(v)

    if status:
        if status not in STATUS_VALUES:
            raise ParametreInvalide("status", f"attendu l'un de {sorted(STATUS_VALUES)}")
        ajoute("statut_recepisse = ?", status)
    if categorie:
        if str(categorie) not in CATEGORIES:
            raise ParametreInvalide("categorie", f"attendu l'un de {sorted(CATEGORIES)}")
        ajoute("categorie = ?", str(categorie))
    if naf:
        nu, pointe = _formes_naf(naf)
        ajoute("(code_naf_ape LIKE ? ESCAPE '\\' OR code_naf_ape LIKE ? ESCAPE '\\')",
               _like(nu) + "%", _like(pointe) + "%")
    if region:
        ajoute("region_siret = ?", region)
    if departement:
        ajoute("departement_siret = ?", departement)
    if code_postal:
        ajoute("code_postal_siret = ?", code_postal)
    if siren:
        ajoute("siren_siret LIKE ? ESCAPE '\\'", _like(siren.strip()) + "%")
    if type_declarant_like:
        ajoute("type_declarant LIKE ? ESCAPE '\\'", f"%{_like(type_declarant_like)}%")
    if deposited_since:
        ajoute("date_depot_dossier >= ?", deposited_since)
    return (" WHERE " + " AND ".join(clauses) if clauses else ""), valeurs


def _ligne(row: tuple) -> dict[str, Any]:
    d = dict(zip(CHAMPS, row))
    lat, virgule, lon = (d["geoloc_cp_siret"] or "").partition(",")
    d["geoloc_cp_siret"] = {"lon": float(lon), "lat": float(lat)} if virgule else None
    return d


class SpectacleClient:
    """LES (Licences entrepreneurs spectacles vivants) — filtres composables.

    Le premier appel télécharge le fichier (~30 Mo) ; les suivants lisent la base locale
    jusqu'à `ttl` secondes. Un téléchargement en échec lève : jamais de donnée périmée
    servie en silence.
    """

    def __init__(self, ttl: float = TTL_S):
        self.ttl = ttl
        self._base: Optional[sqlite3.Connection] = None
        self._charge_a = 0.0
        self._verrou = threading.Lock()

    def _charger(self) -> sqlite3.Connection:
        return charger(_telecharger())

    def _lire(self, *requetes: tuple[str, list[Any]]) -> list[list[tuple]]:
        """Les lignes de chaque requête, toutes lues dans le même fichier."""
        # Une seule connexion, partagée entre threads : le verrou couvre aussi le chargement,
        # pour que dix appels simultanés ne téléchargent pas dix fois le fichier.
        with self._verrou:
            if self._base is None or time.monotonic() - self._charge_a > self.ttl:
                neuve = self._charger()
                if self._base is not None:
                    self._base.close()
                self._base, self._charge_a = neuve, time.monotonic()
            return [self._base.execute(sql, v).fetchall() for sql, v in requetes]

    def search(
        self,
        *,
        status: Optional[str] = "Valide",
        order_by: str = "date_depot_dossier desc",
        limit: int = 20,
        offset: int = 0,
        **filtres: Any,
    ) -> dict[str, Any]:
        """Filtre AND composé sur les LES. Défaut status=Valide.

        Filtres : categorie, naf, region, departement, code_postal, siren,
        type_declarant_like, deposited_since. Rend `{"total_count", "results"}`,
        100 lignes au plus par appel.
        """
        where, valeurs = _filtres(status=status, **filtres)
        tri = _tri(order_by)
        rows, [(total,)] = self._lire(
            (f"SELECT {', '.join(CHAMPS)} FROM les{where} ORDER BY {tri} LIMIT ? OFFSET ?",
             [*valeurs, min(100, max(1, limit)), max(0, offset)]),
            (f"SELECT count(*) FROM les{where}", valeurs))
        return {"total_count": total, "results": [_ligne(r) for r in rows]}

    def get(self, siren: str) -> dict[str, Any]:
        """Tous les récépissés d'un SIREN/SIRET (une structure peut avoir L1+L2+L3)."""
        return self.search(siren=siren, status=None, limit=100)

    def stats(
        self,
        group_by: str,
        *,
        where_filters: Optional[dict] = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        """Nombre de récépissés par valeur de `group_by`, le plus fréquent d'abord.
        `total_count` est le nombre de valeurs distinctes, au-delà de `limit` compris."""
        champ = _champ("group_by", group_by)
        where, valeurs = _filtres(**(where_filters or {}))
        [rows] = self._lire(
            (f"SELECT {champ}, count(*) AS n, count(*) OVER () FROM les{where} "
             f"GROUP BY {champ} ORDER BY n DESC, {champ} LIMIT ?",
             [*valeurs, min(100, max(1, limit))]))
        return {"total_count": rows[0][2] if rows else 0,
                "results": [{champ: v, "n": n} for v, n, _ in rows]}

    def export_url(self, fmt: str = "csv", **filtres: Any) -> str:
        """URL d'export filtrée, servie par l'API tabulaire de data.gouv.fr.

        Elle ne rend que csv et json, 50 000 lignes au plus, et ne sait pas filtrer par
        préfixe : `naf` et `siren` y sont refusés plutôt que rendus incomplets.
        """
        if fmt not in EXPORT_FORMATS:
            raise ParametreInvalide("fmt", f"attendu l'un de {', '.join(EXPORT_FORMATS)}")
        for nom in ("naf", "siren"):
            if filtres.get(nom):
                raise ParametreInvalide(nom, "l'export ne filtre pas sur ce champ ; paginer `search`")
        where, valeurs = _filtres(**filtres)
        [[(total,)]] = self._lire((f"SELECT count(*) FROM les{where}", valeurs))
        if total > EXPORT_MAX:
            raise ParametreInvalide(
                "filtres", f"{total} lignes, au-delà des {EXPORT_MAX} que l'export accepte ; ajouter "
                           f"un filtre (région, catégorie), ou prendre le fichier entier : {FICHIER_URL}")
        operateurs = {
            "status": "statut_recepisse__exact", "categorie": "categorie__exact",
            "region": "region_siret__exact", "departement": "departement_siret__exact",
            "code_postal": "code_postal_siret__exact",
            "type_declarant_like": "type_declarant__contains",
            "deposited_since": "date_depot_dossier__greater",
        }
        params = {operateurs[k]: v for k, v in filtres.items() if v}
        return f"{EXPORT_URL}/{fmt}/" + (f"?{urlencode(params)}" if params else "")
