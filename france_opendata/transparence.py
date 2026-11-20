"""Transparence Santé — les liens d'intérêts déclarés par les entreprises du secteur de la santé.

Source : jeu Opendatasoft `declarations` du portail https://www.transparence.sante.gouv.fr ,
interrogé en direct (API Explore v2.1, sans clé) — c'est le jeu qu'exporte la ressource
du jeu data.gouv « Transparence - Santé ». ~10,5 millions de déclarations
(articles L. 1453-1 et suivants du code de la santé publique) : avantages, conventions
et rémunérations accordés par une entreprise à un bénéficiaire (professionnel de santé,
établissement, association, étudiant, influenceur…).

**Licence : CC BY-NC-SA 4.0, réutilisation restreinte.** La page du jeu sur data.gouv.fr
(lue le 20/11/2026) dit : « La réutilisation des données est restreinte, elle doit être
faite dans le respect de la finalité de la transparence des liens d'intérêts, ce qui
exclut notamment une réutilisation à des fins strictement commerciales », et rappelle que
les données sont **à caractère personnel** (loi du 6 janvier 1978) et que le réutilisateur
doit protéger « les seules données directement identifiantes contre l'indexation par des
moteurs de recherche externes ». Les métadonnées du jeu sur le portail portent la même
licence (`metas.default.license`), éditeur Direction Générale de la Santé.

Ce client ne garde rien : chaque appel part chez le portail, aucune réponse n'est mise en
cache. Il ne rend pas l'adresse postale du bénéficiaire (la ville et le département
suffisent à le distinguer). Chaque réponse porte `source` : producteur, licence et sa
restriction, et la date du dernier traitement des données par le portail
(`metas.default.data_processed`).

Deux lectures :
- `rechercher(...)` : les déclarations, par entreprise (nom ou SIREN) et/ou par
  bénéficiaire (nom, RPPS, ville, département), type, période ; plus récentes d'abord ;
- `par_entreprise(...)` : mêmes filtres, agrégés par entreprise et par type de lien
  (montant total, nombre de déclarations, première et dernière date) — `group_by` ODS.

Gotchas (vérifiés par appel le 20/11/2026) :
- **ne pas additionner les types** : une rémunération ou un avantage peut exécuter une
  convention (`convention_liee`) — le montant d'une convention et celui de ses
  rémunérations décrivent alors le même argent. L'agrégat garde le type séparé ;
- `statut` vaut « Publié » ou « Modifié » : c'est l'état de LA déclaration, pas une
  version — `identifiant_unique` n'apparaît qu'une fois (vérifié sur un bénéficiaire et
  une entreprise) ;
- `montant` peut être absent (une convention sans montant déclaré) : rendu `None`, jamais 0 ;
- avec `group_by`, `total_count` vaut le nombre de groupes RENDUS (borné par `limit`),
  pas leur nombre total : l'agrégat demande `limit + 1` groupes pour dire `suite` ;
- la pagination ODS plafonne `offset + limit` à 10 000 ; au-delà, resserrer les filtres ;
- la ville est écrite librement (« PARIS », « Paris Cedex 12 ») : elle se cherche par mot.
"""
from __future__ import annotations

import re
from typing import Any, Optional

from ._http import DEFAULT_TIMEOUT
from .erreurs import ParametreInvalide
from .opendatasoft import OpendatasoftClient, litteral

PORTAIL = "https://www.transparence.sante.gouv.fr"
DATASET = "declarations"
PAGE = "https://www.data.gouv.fr/datasets/transparence-sante/"
LICENCE = "CC BY-NC-SA 4.0"
LICENCE_URL = "https://creativecommons.org/licenses/by-nc-sa/4.0/deed.fr"
RESTRICTION = ("Réutilisation restreinte à la finalité de transparence des liens d'intérêts, "
               "hors fin strictement commerciale ; données à caractère personnel (loi du 6 janvier "
               "1978), à protéger contre l'indexation par les moteurs de recherche.")
PRODUCTEUR = "Ministère chargé de la santé — Direction Générale de la Santé (Transparence Santé)"
ATTRIBUTION = ("Source : base Transparence - Santé (Direction Générale de la Santé), "
               "transparence.sante.gouv.fr, licence CC BY-NC-SA 4.0.")

TYPES = ("avantage", "convention", "remuneration")
LIMIT_MAX = 100
OFFSET_PLAFOND = 10_000
RPPS_RE = re.compile(r"^\d{11}$")
SIREN_RE = re.compile(r"^\d{9}$")
DEPT_RE = re.compile(r"^(\d{2,3}|2[AB])$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CHAMPS = ("lien_interet,identifiant_unique,montant,date,date_debut,date_fin,motif_lien_interet,"
           "autre_motif,information_evenement,convention_liee,raison_sociale,numero_siren,"
           "secteur_activite,identite,prenom,beneficiaire_categorie,beneficiaire_type,"
           "beneficiaire_identifiant,profession_libelle,structure_exercice,ville,dep_code,"
           "date_publication,statut")


def declaration(r: dict) -> dict[str, Any]:
    """Une déclaration du portail, réduite et regroupée (lien, entreprise, bénéficiaire)."""
    return {
        "type": r.get("lien_interet"),
        "identifiant": r.get("identifiant_unique"),
        "montant": r.get("montant"),
        "date": (r.get("date") or "")[:10] or None,
        "periode": {"debut": r.get("date_debut"), "fin": r.get("date_fin")},
        "motif": r.get("motif_lien_interet"),
        "autre_motif": r.get("autre_motif"),
        "evenement": r.get("information_evenement"),
        "convention_liee": r.get("convention_liee"),
        "entreprise": {"raison_sociale": r.get("raison_sociale"), "siren": r.get("numero_siren"),
                       "secteur": r.get("secteur_activite")},
        "beneficiaire": {
            "nom": r.get("identite"), "prenom": r.get("prenom"),
            "categorie": r.get("beneficiaire_categorie"),
            "identifiant_type": r.get("beneficiaire_type"),
            "identifiant": r.get("beneficiaire_identifiant"),
            "profession": r.get("profession_libelle"),
            "structure": r.get("structure_exercice"),
            "ville": r.get("ville"), "departement": r.get("dep_code"),
        },
        "publiee_le": (r.get("date_publication") or "")[:10] or None,
        "statut": r.get("statut"),
    }


def clause(*, entreprise: Optional[str] = None, siren: Optional[str] = None,
           beneficiaire: Optional[str] = None, rpps: Optional[str] = None,
           ville: Optional[str] = None, departement: Optional[str] = None,
           types: Optional[list[str]] = None, date_min: Optional[str] = None,
           date_max: Optional[str] = None) -> str:
    """La clause `where` ODSQL des filtres ; lève `ParametreInvalide` avant tout appel.
    Il faut au moins une entreprise ou un bénéficiaire (nom, RPPS, ville ou département)."""
    if not any((entreprise, siren, beneficiaire, rpps, ville, departement)):
        raise ParametreInvalide("entreprise", "au moins un critère : entreprise, siren, beneficiaire, "
                                              "rpps, ville ou departement")
    parties = []
    for parametre, valeur, champ in (("entreprise", entreprise, "raison_sociale"),
                                     ("beneficiaire", beneficiaire, "beneficiaire_nom_prenom_com_name"),
                                     ("ville", ville, "ville")):
        if valeur is not None:
            if len(valeur.strip()) < 2:
                raise ParametreInvalide(parametre, "au moins 2 caractères")
            parties.append(f"search({champ}, {litteral(valeur)})")
    if siren is not None:
        if not SIREN_RE.match(siren):
            raise ParametreInvalide("siren", "SIREN de l'entreprise déclarante, 9 chiffres")
        parties.append(f'numero_siren="{siren}"')
    if rpps is not None:
        if not RPPS_RE.match(rpps):
            raise ParametreInvalide("rpps", "identifiant RPPS, 11 chiffres")
        parties.append(f'beneficiaire_type="RPPS/ADELI" and beneficiaire_identifiant="{rpps}"')
    if departement is not None:
        if not DEPT_RE.match(departement.upper()):
            raise ParametreInvalide("departement", "code de département (75, 2A, 974)")
        parties.append(f'dep_code="{departement.upper()}"')
    if types:
        inconnus = [t for t in types if t not in TYPES]
        if inconnus:
            raise ParametreInvalide("types", f"parmi {', '.join(TYPES)}")
        parties.append("lien_interet in (" + ", ".join(f'"{t}"' for t in types) + ")")
    for parametre, valeur, operateur in (("date_min", date_min, ">="), ("date_max", date_max, "<=")):
        if valeur is not None:
            if not DATE_RE.match(valeur):
                raise ParametreInvalide(parametre, "date AAAA-MM-JJ")
            parties.append(f"date {operateur} date'{valeur}'")
    return " and ".join(parties)


class TransparenceSanteClient:
    """Liens d'intérêts déclarés (Transparence Santé), en direct, sans cache. Sans clé."""

    def __init__(self, timeout=DEFAULT_TIMEOUT):
        self.ods = OpendatasoftClient(PORTAIL, timeout=timeout)

    def source(self) -> dict[str, Any]:
        """Attribution, licence et date du dernier traitement des données par le portail."""
        metas = (self.ods.dataset(DATASET).get("metas") or {}).get("default") or {}
        return {"producteur": PRODUCTEUR, "licence": metas.get("license"), "licence_url": LICENCE_URL,
                "restriction": RESTRICTION, "attribution": ATTRIBUTION, "page": PAGE,
                "donnees_traitees_le": metas.get("data_processed")}

    @staticmethod
    def _bornes(limit: int, offset: int) -> None:
        if not 1 <= limit <= LIMIT_MAX:
            raise ParametreInvalide("limit", f"entre 1 et {LIMIT_MAX}")
        if offset < 0 or offset + limit > OFFSET_PLAFOND:
            raise ParametreInvalide("offset", f"offset + limit au plus {OFFSET_PLAFOND} : resserrer les filtres")

    def rechercher(self, *, limit: int = 20, offset: int = 0, **filtres: Any) -> dict[str, Any]:
        """Les déclarations qui répondent à tous les filtres (`clause`), plus récentes
        d'abord. Renvoie `{total, declarations, source}`."""
        where = clause(**filtres)
        self._bornes(limit, offset)
        page = self.ods.records(DATASET, where=where, select=_CHAMPS, order_by="date desc",
                                limit=limit, offset=offset)
        return {"total": page.get("total_count", 0),
                "declarations": [declaration(r) for r in page.get("results", [])],
                "source": self.source()}

    def par_entreprise(self, *, limit: int = 50, offset: int = 0, **filtres: Any) -> dict[str, Any]:
        """Les mêmes déclarations agrégées par entreprise et par type de lien, montant
        total décroissant. Renvoie `{groupes, suite, source}` : `suite` dit s'il reste des
        groupes après cette page (le portail ne donne pas leur nombre). Ne pas additionner
        les types entre eux (cf. docstring du module)."""
        where = clause(**filtres)
        if limit >= LIMIT_MAX:
            raise ParametreInvalide("limit", f"entre 1 et {LIMIT_MAX - 1}")
        self._bornes(limit + 1, offset)
        page = self.ods.records(
            DATASET, where=where,
            select=("raison_sociale,numero_siren,lien_interet,sum(montant) as montant_total,"
                    "count(*) as declarations,min(date) as premiere,max(date) as derniere"),
            group_by="raison_sociale,numero_siren,lien_interet", order_by="montant_total desc",
            limit=limit + 1, offset=offset)
        resultats = page.get("results", [])
        groupes = [{"entreprise": {"raison_sociale": g.get("raison_sociale"), "siren": g.get("numero_siren")},
                    "type": g.get("lien_interet"), "montant_total": g.get("montant_total"),
                    "declarations": g.get("declarations"),
                    "premiere": (g.get("premiere") or "")[:10] or None,
                    "derniere": (g.get("derniere") or "")[:10] or None}
                   for g in resultats[:limit]]
        return {"groupes": groupes, "suite": len(resultats) > limit, "source": self.source()}
