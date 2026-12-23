"""Contrôle des identifiants reçus, avant de les placer dans une adresse ou un filtre.

Dans un chemin : `segment`, ou un contrôle de forme quand il y en a une (`siren`, `siret`,
`commune`). Dans un filtre : le contrôle de forme, ou `opendatasoft.litteral`.

Le refus est un `ParametreInvalide`, avant tout appel amont. Il ne recopie pas la valeur.
"""
from __future__ import annotations

import re
from urllib.parse import quote

from .erreurs import ParametreInvalide


def segment(parametre: str, valeur: str) -> str:
    """`valeur` encodée, prête à former UN segment de chemin. Tout est encodé, parenthèses
    comprises : Cellar (CJUE) répond 404 à `62026TO0574(01)` et 200 à `62026TO0574%2801%29`."""
    if not isinstance(valeur, str) or valeur.strip() in ("", ".", "..") or re.search(r"[/\\]", valeur):
        raise ParametreInvalide(parametre, "identifiant non vide, sans barre, autre que « . » ou « .. »")
    return quote(valeur, safe="")


def _chiffres(parametre: str, valeur: str, n: int) -> str:
    v = re.sub(r"\s", "", valeur) if isinstance(valeur, str) else ""  # « 552 100 554 »
    if not re.fullmatch(rf"[0-9]{{{n}}}", v):
        raise ParametreInvalide(parametre, f"{n} chiffres attendus")
    return v


def siren(valeur: str) -> str:
    return _chiffres("siren", valeur, 9)


def siret(valeur: str) -> str:
    return _chiffres("siret", valeur, 14)


def commune(valeur: str) -> str:
    v = valeur.strip().upper() if isinstance(valeur, str) else ""
    if not re.fullmatch(r"(?:[0-9]{2}|2[AB])[0-9]{3}", v):
        raise ParametreInvalide("code_commune", "code INSEE de commune attendu (59350, 2A004)")
    return v
