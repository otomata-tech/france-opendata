"""
INSEE Sirene API Client for French company data.

Requires: requests

Authentication:
    SIRENE_API_KEY: API key from https://portail-api.insee.fr/
"""

import base64
import re
from datetime import date, datetime, timedelta
from typing import Optional, Dict, Any, List

import requests

import os

from . import chemin
from ._http import DEFAULT_TIMEOUT
from .erreurs import ParametreInvalide


EMPLOYEE_RANGES = [
    {'code': 'NN', 'label': 'Unités non employeuses', 'min': 0, 'max': 0},
    {'code': '00', 'label': '0 salarié', 'min': 0, 'max': 0},
    {'code': '01', 'label': '1 ou 2 salariés', 'min': 1, 'max': 2},
    {'code': '02', 'label': '3 à 5 salariés', 'min': 3, 'max': 5},
    {'code': '03', 'label': '6 à 9 salariés', 'min': 6, 'max': 9},
    {'code': '11', 'label': '10 à 19 salariés', 'min': 10, 'max': 19},
    {'code': '12', 'label': '20 à 49 salariés', 'min': 20, 'max': 49},
    {'code': '21', 'label': '50 à 99 salariés', 'min': 50, 'max': 99},
    {'code': '22', 'label': '100 à 199 salariés', 'min': 100, 'max': 199},
    {'code': '31', 'label': '200 à 249 salariés', 'min': 200, 'max': 249},
    {'code': '32', 'label': '250 à 499 salariés', 'min': 250, 'max': 499},
    {'code': '41', 'label': '500 à 999 salariés', 'min': 500, 'max': 999},
    {'code': '42', 'label': '1 000 à 1 999 salariés', 'min': 1000, 'max': 1999},
    {'code': '51', 'label': '2 000 à 4 999 salariés', 'min': 2000, 'max': 4999},
    {'code': '52', 'label': '5 000 à 9 999 salariés', 'min': 5000, 'max': 9999},
    {'code': '53', 'label': '10 000 salariés et plus', 'min': 10000, 'max': None},
]


def _forme(parametre: str, valeur: str, motif: str, attendu: str) -> str:
    v = valeur.strip() if isinstance(valeur, str) else ""
    if not re.fullmatch(motif, v):
        raise ParametreInvalide(parametre, attendu)
    return v


def _texte(parametre: str, valeur: str) -> str:
    """Suite de mots entre guillemets ; guillemets et barres inverses reçus deviennent des espaces."""
    v = " ".join(re.sub(r'["\\]', " ", valeur).split()) if isinstance(valeur, str) else ""
    if not v:
        raise ParametreInvalide(parametre, "texte non vide attendu")
    return f'"{v}"'


def _nafs(params: Dict[str, Any]) -> List[str]:
    codes = [_forme("naf", c, r"[0-9]{2}(\.[0-9]{1,2}[A-Z])?", "code NAF (62.01Z) ou division (62) attendu")
             for c in params.get("naf_codes") or []]
    return [f"{c}.*" if len(c) == 2 else c for c in codes]


def _categories(cle: str, params: Dict[str, Any]) -> List[str]:
    return [_forme(cle, c, "[0-9]{4}", "catégorie juridique à 4 chiffres attendue") for c in params.get(cle) or []]


def _tranches(params: Dict[str, Any]) -> List[str]:
    codes = "|".join(t["code"] for t in EMPLOYEE_RANGES)
    return [_forme("employees", t, codes, f"tranche d'effectif attendue : {codes}")
            for t in params.get("employee_ranges") or []]


def _creation(champ: str, params: Dict[str, Any]) -> List[str]:
    bornes = []
    for cle, parametre in (("created_after", "date_min"), ("created_before", "date_max")):
        valeur = params.get(cle)
        if valeur:
            valeur = _forme(parametre, valeur, "[0-9]{4}-[0-9]{2}-[0-9]{2}", "date AAAA-MM-JJ attendue")
            try:
                date.fromisoformat(valeur)
            except ValueError:
                raise ParametreInvalide(parametre, "date AAAA-MM-JJ attendue") from None
        bornes.append(valeur or "*")
    return [] if bornes == ["*", "*"] else [f"{champ}:[{bornes[0]} TO {bornes[1]}]"]


def _un_de(champ: str, valeurs: List[str]) -> List[str]:
    return [f"({' OR '.join(f'{champ}:{v}' for v in valeurs)})"] if valeurs else []


def _periode_courante(conditions: List[str]) -> List[str]:
    """Les conditions vraies ensemble, sur la période sans date de fin. Un `periode()` par
    condition trouverait aussi un code quitté depuis des années."""
    return [f"periode({' AND '.join(conditions)} AND -dateFin:*)"] if conditions else []


class SireneClient:
    """
    INSEE Sirene API client for French company data.

    Features:
    - Company search with filters
    - Company lookup by SIREN
    - Establishment (SIRET) listing
    """

    BASE_URL = "https://api.insee.fr/api-sirene/3.11"
    TOKEN_URL = "https://auth.insee.net/auth/realms/apim-gravitee/protocol/openid-connect/token"

    def __init__(self, api_key: str = None, secret: str = None):
        """
        Initialize Sirene client.

        Args:
            api_key: API key from new portal (preferred)
            secret: Legacy OAuth credentials (base64 of client_id:client_secret)
        """
        self.api_key = api_key or os.environ.get("SIRENE_API_KEY")
        self.secret = secret or os.environ.get("SIRENE_SECRET")
        self._token = None
        self._token_expiry = None
        self.timeout = DEFAULT_TIMEOUT

    def _get_headers(self) -> dict:
        """Get authorization headers."""
        headers = {"Accept": "application/json"}

        if self.api_key:
            headers["X-INSEE-Api-Key-Integration"] = self.api_key
            return headers

        headers["Authorization"] = f"Bearer {self._get_token()}"
        return headers

    def _get_token(self) -> str:
        """Get valid OAuth2 token (legacy)."""
        if self._token and self._token_expiry and datetime.now() < self._token_expiry:
            return self._token

        if not self.secret:
            raise ValueError(
                "SIRENE_API_KEY or SIRENE_SECRET not set. "
                "Get API key from https://portail-api.insee.fr/"
            )

        try:
            decoded = base64.b64decode(self.secret).decode("ascii")
            client_id, client_secret = decoded.split(":", 1)
        except Exception as e:
            raise ValueError(f"Invalid SIRENE_SECRET format: {e}")

        resp = requests.post(
            self.TOKEN_URL,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": client_secret,
            },
            timeout=self.timeout,
        )

        if not resp.ok:
            raise Exception(f"Token error: {resp.status_code} {resp.text}")

        data = resp.json()
        self._token = data["access_token"]
        self._token_expiry = datetime.now() + timedelta(seconds=data["expires_in"] - 60)
        return self._token

    def _build_query(self, params: Dict[str, Any]) -> str:
        """Requête `q` de /siren : les champs historisés sont lus sur la période courante."""
        courante = []
        if params.get("active_only", True):
            courante.append("etatAdministratifUniteLegale:A")
        courante += _un_de("activitePrincipaleUniteLegale", _nafs(params))
        courante += _un_de("categorieJuridiqueUniteLegale", _categories("legal_categories", params))
        courante += [f"-categorieJuridiqueUniteLegale:{c}" for c in _categories("exclude_legal", params)]
        if params.get("name"):
            courante.append(f"denominationUniteLegale:{_texte('name', params['name'])}")

        conditions = _periode_courante(courante)
        conditions += _un_de("trancheEffectifsUniteLegale", _tranches(params))
        conditions += _creation("dateCreationUniteLegale", params)
        return " AND ".join(conditions)

    def _build_siret_query(self, params: Dict[str, Any]) -> str:
        """Requête `q` de /siret. Seuls l'état et l'activité de l'établissement y sont
        historisés : l'API refuse (400) `periode()` autour des autres champs."""
        courante = []
        if params.get("active_only", True):
            courante.append("etatAdministratifEtablissement:A")
        courante += _un_de("activitePrincipaleEtablissement", _nafs(params))

        conditions = _periode_courante(courante)
        if params.get("headquarters_only", False):
            conditions.append("etablissementSiege:true")
        conditions += _un_de("trancheEffectifsEtablissement", _tranches(params))
        conditions += _un_de("categorieJuridiqueUniteLegale", _categories("legal_categories", params))
        if params.get("postal_code"):
            conditions.append(f"codePostalEtablissement:{_forme('postal_code', params['postal_code'], '[0-9]{5}', '5 chiffres attendus')}")
        if params.get("city"):
            conditions.append(f"libelleCommuneEtablissement:{_texte('city', params['city']).upper()}")
        if params.get("name"):
            conditions.append(f"denominationUniteLegale:{_texte('name', params['name'])}")
        conditions += _creation("dateCreationEtablissement", params)
        return " AND ".join(conditions)

    def _chercher(self, ressource: str, liste: str, params: Dict[str, Any]) -> Dict[str, Any]:
        """Une recherche. L'API répond 404 quand rien ne correspond : liste vide ici."""
        resp = requests.get(
            f"{self.BASE_URL}/{ressource}",
            params=params,
            headers=self._get_headers(),
            timeout=self.timeout,
        )
        if resp.status_code == 404 and "Aucun élément trouvé" in resp.text:
            return {"header": {"total": 0, "debut": params.get("debut", 0), "nombre": 0}, liste: []}
        if not resp.ok:
            raise Exception(f"API error: {resp.status_code} {resp.text}")
        return resp.json()

    def search(
        self,
        naf: List[str] = None,
        employees: List[str] = None,
        legal_categories: List[str] = None,
        exclude_legal: List[str] = None,
        date_min: str = None,
        date_max: str = None,
        name: str = None,
        active_only: bool = True,
        limit: int = 20,
        offset: int = 0,
        params: Dict[str, Any] = None,  # Legacy: accept dict directly
    ) -> Dict[str, Any]:
        """
        Search companies (unités légales).

        Args:
            naf: List of current NAF codes or divisions (e.g. ['62.01Z', '62'])
            employees: List of employee range codes (e.g. ['11', '12'])
            legal_categories: List of legal category codes
            exclude_legal: List of legal category codes to exclude
            date_min: Created after (YYYY-MM-DD)
            date_max: Created before (YYYY-MM-DD)
            name: Consecutive words of the company name
            active_only: Only active companies (default True)
            limit: Max results (default 20)
            offset: Pagination offset
            params: Legacy dict-based parameters (deprecated)

        Returns:
            API response with unitesLegales array
        """
        # Support legacy dict-based call
        if params is not None:
            naf = params.get("naf_codes") or params.get("naf", naf)
            employees = params.get("employee_ranges") or params.get("employees", employees)
            legal_categories = params.get("legal_categories", legal_categories)
            exclude_legal = params.get("exclude_legal", exclude_legal)
            name = params.get("name", name)
            date_min = params.get("created_after") or params.get("date_min", date_min)
            date_max = params.get("created_before") or params.get("date_max", date_max)
            active_only = params.get("active_only", active_only)
            limit = params.get("limit", limit)
            offset = params.get("offset", offset)

        search_params = {
            "naf_codes": naf or [],
            "employee_ranges": employees,
            "legal_categories": legal_categories or [],
            "exclude_legal": exclude_legal or [],
            "name": name,
            "created_after": date_min,
            "created_before": date_max,
            "active_only": active_only,
        }

        query_params = {}
        query = self._build_query(search_params)
        if query:
            query_params["q"] = query

        query_params["nombre"] = limit
        if offset:
            query_params["debut"] = offset

        query_params["champs"] = ",".join([
            "siren", "denominationUniteLegale", "sigleUniteLegale",
            "dateCreationUniteLegale", "trancheEffectifsUniteLegale",
            "categorieJuridiqueUniteLegale", "activitePrincipaleUniteLegale",
            "etatAdministratifUniteLegale", "nicSiegeUniteLegale",
            "nomUniteLegale", "prenom1UniteLegale", "categorieEntreprise"
        ])

        return self._chercher("siren", "unitesLegales", query_params)

    def get_by_siren(self, siren: str) -> Dict[str, Any]:
        """
        Get company details by SIREN number.

        Args:
            siren: 9-digit SIREN number

        Returns:
            Company data
        """
        resp = requests.get(
            f"{self.BASE_URL}/siren/{chemin.siren(siren)}",
            headers=self._get_headers(),
            timeout=self.timeout,
        )

        if not resp.ok:
            raise Exception(f"API error: {resp.status_code} {resp.text}")

        return resp.json().get("uniteLegale", {})

    def get_establishments(
        self, siren: str, active_only: bool = True
    ) -> List[Dict[str, Any]]:
        """
        Get all establishments (SIRET) for a company.

        Args:
            siren: Company SIREN number
            active_only: Only return active establishments

        Returns:
            List of establishments
        """
        conditions = [f"siren:{chemin.siren(siren)}"]
        if active_only:
            conditions += _periode_courante(["etatAdministratifEtablissement:A"])
        return self._chercher("siret", "etablissements",
                              {"q": " AND ".join(conditions), "nombre": 1000})["etablissements"]

    def search_siret(
        self,
        naf: List[str] = None,
        employees: List[str] = None,
        legal_categories: List[str] = None,
        postal_code: str = None,
        city: str = None,
        name: str = None,
        date_min: str = None,
        date_max: str = None,
        active_only: bool = True,
        headquarters_only: bool = False,
        limit: int = 20,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """
        Search establishments (SIRET) with location filters.

        Args:
            naf: List of current NAF codes or divisions
            employees: List of employee range codes
            legal_categories: List of legal category codes
            postal_code: Postal code filter
            city: Consecutive words of the city name (PARIS also finds PARIS 11)
            name: Consecutive words of the company name
            date_min: Created after (YYYY-MM-DD)
            date_max: Created before (YYYY-MM-DD)
            active_only: Only active establishments
            headquarters_only: Only headquarters (siège)
            limit: Max results
            offset: Pagination offset

        Returns:
            API response with etablissements array
        """
        search_params = {
            "naf_codes": naf or [],
            "employee_ranges": employees,
            "legal_categories": legal_categories or [],
            "postal_code": postal_code,
            "city": city,
            "name": name,
            "created_after": date_min,
            "created_before": date_max,
            "active_only": active_only,
            "headquarters_only": headquarters_only,
        }

        query_params = {}
        query = self._build_siret_query(search_params)
        if query:
            query_params["q"] = query

        query_params["nombre"] = limit
        if offset:
            query_params["debut"] = offset

        return self._chercher("siret", "etablissements", query_params)

    def get_siret(self, siret: str) -> Dict[str, Any]:
        """
        Get establishment details by SIRET number.

        Args:
            siret: 14-digit SIRET number

        Returns:
            Establishment data
        """
        resp = requests.get(
            f"{self.BASE_URL}/siret/{chemin.siret(siret)}",
            headers=self._get_headers(),
            timeout=self.timeout,
        )

        if not resp.ok:
            raise Exception(f"API error: {resp.status_code} {resp.text}")

        return resp.json().get("etablissement", {})

    def get_headquarters(self, siren: str) -> Optional[Dict[str, Any]]:
        """
        Get company headquarters with full address.

        Args:
            siren: 9-digit SIREN number

        Returns:
            Headquarters establishment with address, or None if not found
        """
        siren = chemin.siren(siren)
        resp = requests.get(
            f"{self.BASE_URL}/siret",
            params={
                "q": f"siren:{siren} AND etablissementSiege:true",
                "nombre": 1,
            },
            headers=self._get_headers(),
            timeout=self.timeout,
        )

        if not resp.ok:
            raise Exception(f"API error: {resp.status_code} {resp.text}")

        establishments = resp.json().get("etablissements", [])
        if not establishments:
            return None

        etab = establishments[0]
        addr = etab.get("adresseEtablissement", {})

        return {
            "siret": etab.get("siret"),
            "siren": siren,
            "nic": etab.get("nic"),
            "is_headquarters": True,
            "is_active": etab.get("etatAdministratifEtablissement") == "A",
            "address": {
                "street": " ".join(filter(None, [
                    addr.get("numeroVoieEtablissement"),
                    addr.get("typeVoieEtablissement"),
                    addr.get("libelleVoieEtablissement"),
                ])),
                "postal_code": addr.get("codePostalEtablissement"),
                "city": addr.get("libelleCommuneEtablissement"),
                "cedex": addr.get("libelleCedexEtablissement"),
                "country": addr.get("libellePaysEtrangerEtablissement") or "FRANCE",
            },
            "naf_code": etab.get("activitePrincipaleEtablissement"),
            "employees": etab.get("trancheEffectifsEtablissement"),
            "created_at": etab.get("dateCreationEtablissement"),
        }
