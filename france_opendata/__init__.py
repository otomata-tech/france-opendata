"""france-opendata — connecteurs data publique France (open data).

- EntreprisesClient : recherche-entreprises.api.gouv.fr (identité, dirigeants, finances) — sans clé
- InpiClient        : INPI/BCE (bilans, ratios) — sans clé
- BodaccClient      : BODACC (créations, ventes, procédures collectives) — sans clé
- BoampClient       : BOAMP (avis de marchés publics) — parquet DuckDB via dump DILA, extra [stock]
- DvfClient         : DVF+ Cerema (transactions immobilières, comparables, depuis 2014) — sans clé
- DpeClient         : DPE ADEME (diagnostics perf énergétique logements, étiquettes, depuis 2021) — sans clé
- BdTopoClient      : IGN BDTOPO V3 via WFS (bâti existant d'une parcelle) — sans clé
- SitadelClient     : Sit@del SDES/DiDo (permis de construire/aménager) — sans clé, fichiers nationaux à pré-fetcher
- SireneClient      : INSEE Sirene (SIRET, siège) — clé via env SIRENE_API_KEY
- GeorisquesClient  : Géorisques — ICPE (régime, IED, Seveso, DREAL) + risques naturels d'une commune (GASPAR) + aléa argiles (RGA) — sans clé
- EnedisClient      : Enedis conso élec annuelle par adresse (signaux MWh) — sans clé
- BdnbClient        : bâtiments et le SIREN de leur propriétaire personne morale (CSTB)
- BegesClient       : bilans GES déclarés (ADEME) — joignables par SIREN, pas par adresse
- IrepClient        : émissions déclarées par ÉTABLISSEMENT, avec SIRET (Géorisques)
- ElusClient        : maires et présidents d'EPCI (Répertoire National des Élus)
- LannuaireClient   : services publics et leurs responsables nommés (DILA)
- DecpClient        : marchés publics ATTRIBUÉS — titulaire, montant, notification
- DpeTertiaireClient: DPE des bâtiments NON résidentiels (ADEME) — secteur ERP, surface,
                      étiquette, coordonnées déjà en Lambert 93
- OdreClient        : ODRÉ conso élec des sites raccordés au réseau de TRANSPORT (RTE)
                      — l'étage qu'Enedis ne voit pas, sans clé
- BanClient         : Base Adresse Nationale (géocodage / reverse) — sans clé
- ApiCartoClient    : cadastre IGN (parcelle en un point/géométrie), WFS Géoplateforme — sans clé
- PvgisClient       : PVGIS JRC (productible solaire annuel pour un point + kWc) — sans clé
- IgnClient         : IGN Géoplateforme navigation — isochrone (zone atteignable en N min à pied/voiture, GeoJSON) — sans clé
- OverpassClient    : OpenStreetMap Overpass — POIs par tag sur une zone (commune/dept/bbox), recensement exhaustif en 1 appel — sans clé
- GpuClient         : Géoportail de l'Urbanisme (zonage PLU/PLUi d'un point, prescriptions, servitudes, règlement écrit par idurba) — sans clé
- QpvClient         : Quartiers Prioritaires de la Ville (dataset national, par commune / proximité d'un point) — sans clé
- InseeMelodiClient : INSEE Mélodi — données locales par commune (population, familles, revenus, logement) — sans clé
- InseeIrisClient   : INSEE recensement à l'IRIS (quartier) — parquet bundlé RP 2021, par IRIS ou par commune/arrondissement — extra [stock]
- EpfifClient       : secteurs d'intervention EPFIF (Île-de-France) — scrape live de la page cartographie + cache TTL — sans clé
- SpectacleClient   : Licences entrepreneurs spectacles vivants (ministère de la Culture, data.gouv.fr) — sans clé
- OpendatasoftClient: client générique Opendatasoft Explore v2.1 (tout portail ODS public)
- FinessClient      : annuaire établissements sanitaires/médico-sociaux FINESS (data.gouv) — sans clé
- HasEssmsClient    : évaluations ESSMS (HAS, DuckDB sur parquet) — sans clé, extra [sante]
- AidesClient       : aides publiques aux entreprises (data.aides-entreprises.fr, dumps quotidiens en cache TTL) — filtre géo hiérarchique + effectif + nature + échéance — sans clé
- BdpmClient        : base de données publique des médicaments (ANSM/HAS) — recherche, fiche CIS avec informations de sécurité — sans clé, fichiers en mémoire TTL 24 h
- ClinicalTrialsClient : ClinicalTrials.gov API v2 — essais, fiche NCT avec les sites d'un pays — sans clé
- CtisClient        : CTIS, registre européen des essais (portail public de l'EMA) — sans clé
- PubmedClient      : PubMed (E-utilities NCBI, 3 req/s sans clé) — sans clé
- EuropePmcClient   : Europe PMC (EMBL-EBI) — recherche, notice par PMID ou DOI avec résumé — sans clé
- TransparenceSanteClient : liens d'intérêts déclarés (Transparence Santé, ODS en direct, sans cache) — CC BY-NC-SA 4.0, réutilisation restreinte, données nominatives — sans clé
- BofipClient       : BOFiP-Impôts, doctrine fiscale en vigueur (DGFiP, data.economie.gouv.fr) — recherche par mots, lecture d'un BOI — sans clé
- gels_avoirs (module) : registre national des gels d'avoirs (DG Trésor) — validation, contrôle d'un nom (et prénom), fraîcheur d'une copie ; téléchargement `gels_avoirs_ingest`. Pur, stockage au consommateur (service FOD = PostgreSQL).
- acco (module)     : accords d'entreprise (base nationale des accords collectifs, DILA, depuis 09/2017) — parser `acco.parse_acco` + crawler `acco_ingest`, extra [stock] (defusedxml). Stockage/recherche au consommateur (oto-backend = PostgreSQL).

Refus d'entrée : `ParametreInvalide` (sous-classe de ValueError) nomme le paramètre
fautif, levée avant tout appel amont — un consommateur la rend en 400.

Honnêteté de la donnée servie (une valeur qu'on ne peut pas servir telle quelle est
MARQUÉE, jamais corrigée ni tue) — trois modules purs, sans I/O :
- alertes (module)  : le vocabulaire FERMÉ des codes d'alerte + la certitude que chacun engage (prouvé vs inféré). Contrat lu par du code, publié dans l'OpenAPI du service.
- finances (module) : bloc `finances` de Recherche Entreprises — le 0 code l'absence, l'unité du dépôt n'est pas transmise. Appliqué par `EntreprisesClient`.
- liasse (module)   : liasse INPI — la sentinelle INT32 du parquet confond « poste absent » et « montant qui a débordé ». Appliqué par `InpiClient`.
- compact (module)  : lecture agent des fiches entreprise et ICPE (projection qui garde les alertes, profil multi-sources, lot) — pur, clients passés en paramètre.

Lib autonome (dépend de `requests` uniquement). Source unique partagée entre projets
(remplace la duplication des connecteurs).
"""
from .entreprises import EntreprisesClient
from .sirene import SireneClient
from .inpi import InpiClient
from .bodacc import BodaccClient
from .boamp import BoampClient
from .dvf import DvfClient
from .dpe import DpeClient
from .bdtopo import BdTopoClient
from .sitadel import SitadelClient
from .georisques import GeorisquesClient
from .enedis import EnedisClient
from .bdnb import BdnbClient
from .beges import BegesClient
from .irep import IrepClient
from .elus import ElusClient
from .lannuaire import LannuaireClient
from .decp import DecpClient
from .dpe_tertiaire import DpeTertiaireClient
from .odre import OdreClient
from . import resolution  # noqa: F401  (rapprochement site → établissement)
from .ban import BanClient
from .apicarto import ApiCartoClient
from .pvgis import PvgisClient
from .ign import IgnClient
from .osm import OverpassClient
from .gpu import GpuClient
from .qpv import QpvClient
from .insee_melodi import InseeMelodiClient
from .insee_iris import InseeIrisClient  # import lazy de duckdb (extra [stock]) dans _connect
from .epfif import EpfifClient
from .opendatasoft import OpendatasoftClient
from .culture_spectacle import SpectacleClient
from .finess import FinessClient
from .has_essms import HasEssmsClient  # import lazy de duckdb (extra [sante]) dans _connect
from .egapro import EgaproClient
from .frenchtech import FrenchTechClient
from .aides import AidesClient
from .bofip import BofipClient
from .bdpm import BdpmClient
from .clinicaltrials import ClinicalTrialsClient
from .ctis import CtisClient
from .pubmed import PubmedClient
from .europepmc import EuropePmcClient
from .transparence import TransparenceSanteClient
from .erreurs import ParametreInvalide  # refus d'entrée nommé (ValueError), cf. erreurs.py
# ACCO = parser + crawler (pas de client de requête) : importer `france_opendata.acco`
# (parse_acco) et `france_opendata.acco_ingest` directement. Idem pour le registre des
# gels d'avoirs : `france_opendata.gels_avoirs` (pur) et `gels_avoirs_ingest` (téléchargement).

__all__ = ["EntreprisesClient", "SireneClient", "InpiClient", "BodaccClient", "BoampClient", "DvfClient", "DpeClient",
           "BdTopoClient", "SitadelClient", "GeorisquesClient",
           "EnedisClient", "OdreClient", "BdnbClient", "BegesClient", "IrepClient", "ElusClient", "LannuaireClient", "DecpClient", "DpeTertiaireClient", "BanClient", "ApiCartoClient", "PvgisClient",
           "IgnClient", "OverpassClient", "GpuClient", "QpvClient", "InseeMelodiClient", "InseeIrisClient", "EpfifClient",
           "OpendatasoftClient", "SpectacleClient", "FinessClient", "HasEssmsClient",
           "EgaproClient", "FrenchTechClient", "AidesClient", "BofipClient", "BdpmClient", "ClinicalTrialsClient", "CtisClient",
           "PubmedClient", "EuropePmcClient", "TransparenceSanteClient", "ParametreInvalide"]
