"""Contrôle des identifiants de chemin : toute valeur reçue placée dans le chemin d'une URL
passe par `segment`, ou par un contrôle de forme quand elle en a une (`siren`, `siret`).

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
    v = valeur.strip() if isinstance(valeur, str) else ""
    if not re.fullmatch(rf"[0-9]{{{n}}}", v):
        raise ParametreInvalide(parametre, f"{n} chiffres attendus")
    return v


def siren(valeur: str) -> str:
    return _chiffres("siren", valeur, 9)


def siret(valeur: str) -> str:
    return _chiffres("siret", valeur, 14)
