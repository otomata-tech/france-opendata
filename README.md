# france-opendata

Connecteurs Python pour la **data publique française** (open data), extraits pour être
partagés entre projets (source unique, pas de duplication).

| Client | Source | Clé |
|---|---|---|
| `EntreprisesClient` | recherche-entreprises.api.gouv.fr (identité, dirigeants, finances) | — |
| `InpiClient` | INPI/BCE (bilans, ratios) | — |
| `BodaccClient` | BODACC (créations, ventes, procédures collectives) | — |
| `BoampClient` | BOAMP (avis de marchés publics, DILA OpenDataSoft) | — |
| `acco` (module) | ACCO (accords d'entreprise, base nationale des accords collectifs, DILA, depuis 09/2017) — parser `acco.parse_acco` + crawler `acco_ingest`, extra `[stock]` (defusedxml). Stockage/recherche au consommateur (oto-backend = PostgreSQL). | — |
| `DvfClient` | DVF+ Cerema (transactions immobilières, comparables, depuis 2014) | — |
| `SireneClient` | INSEE Sirene (SIRET, siège) | `SIRENE_API_KEY` (env) |
| `BdTopoClient` | IGN BDTOPO V3 via WFS (bâti existant d'une parcelle : emprise au sol, CES réel, usages, hauteurs) | — |
| `SitadelClient` | Sit@del SDES/DiDo (permis de construire/aménager, demandeurs SIREN) — fichiers nationaux à pré-fetcher, pas d'API query-able | — |
| `BofipClient` | BOFiP-Impôts, doctrine fiscale en vigueur (DGFiP, jeu `bofip-vigueur` de data.economie.gouv.fr, Licence Ouverte v2.0) : `rechercher(query)` (tous les mots, extrait autour du premier trouvé), `lire("BOI-…")` (texte intégral, suffixe de version `-AAAAMMJJ` toléré) | — |
| `gels_avoirs` (module) | Registre national des gels d'avoirs (DG Trésor, ~7 400 inscrits, un JSON de ~13 Mo) : `gels_avoirs_ingest.telecharger()` → (publication, lignes) ; `gels_avoirs.controler(lignes, nom, prenom)` → TOUTES les correspondances sur le nom, chacune marquée `nom_et_prenom` ou `nom_seul` (prénom en tête) ; noms normalisés sans accents ni casse, lettres latines non décomposables (ł, ø, ß, æ, œ, ı, ə…) translittérées. Lève `RegistreInvalide` sur un registre vide, tronqué (< 1 000 inscrits) ou trop ancien (`verifier_fraicheur`) au lieu de conclure « aucune correspondance ». `gels_avoirs_ingest.telecharger_copie()` lit la copie du ministère (data.economie.gouv.fr) quand le site du registre est en panne. Pur, stockage au consommateur. | — |
| `FrenchTechClient` | Capitale French Tech (WordPress REST live) : annuaire écosystème (startups/structures/prestataires, dirigeant+email+tel), événements, appels à projet, financements + French Tech Central (Synbird) — défaut Aix-Marseille, `base_url` paramétrable | — |
| `BdpmClient` | Base de données publique des médicaments (ANSM, HAS, Assurance maladie ; Licence Ouverte v1.0, date de mise à jour de la base rendue avec chaque réponse comme la licence l'exige) : `rechercher(q)` par dénomination ou substance, `fiche(cis)` avec composition, présentations, SMR/ASMR, conditions de prescription et bloc `securite` (informations importantes ANSM, ruptures et tensions, MITM). Fichiers en mémoire, TTL 24 h | — |
| `ClinicalTrialsClient` | ClinicalTrials.gov, API v2 : `rechercher(condition=, intervention=, promoteur=, terme=, pays="France", statuts=, page_token=)`, `essai("NCT…")` avec les sites du pays (sans contact nominatif) | — |
| `CtisClient` | CTIS, registre européen des essais (API du portail public euclinicaltrials.eu, non documentée : une réponse hors forme lève `ReponseInattendue`) : `rechercher(texte=, condition=, promoteur=, produit=, pays=["FR"], statuts=[3, 4])`, `essai("2024-520051-24-00", pays="FR")` | — |
| `PubmedClient` | PubMed par les E-utilities NCBI (3 req/s sans clé, cadence tenue par le client) : `rechercher(query)` en syntaxe PubMed, `article(pmid)` ; une requête refusée lève `PubmedErreur` | — |
| `EuropePmcClient` | Europe PMC (EMBL-EBI) : `rechercher(query, curseur=)`, `article(pmid= \| doi=)` avec résumé et liens de texte intégral | — |
| `TransparenceSanteClient` | Transparence Santé, liens d'intérêts déclarés par les entreprises de santé (jeu ODS `declarations` de transparence.sante.gouv.fr, en direct, sans cache). **CC BY-NC-SA 4.0, réutilisation restreinte** (hors fin strictement commerciale) et données nominatives : chaque réponse porte `source` (attribution, licence, restriction, date de traitement des données). `rechercher(entreprise=, siren=, beneficiaire=, rpps=, ville=, departement=, types=, date_min=, date_max=)`, `par_entreprise(...)` (montant et nombre par entreprise et par type, `suite`) ; adresse postale non rendue | — |
| `compact` (module) | Lecture agent des fiches entreprise et ICPE, pure (clients passés en paramètre) : `compact_identity`, `rechercher` (seconde passe « SCI ASC » → forme juridique, avertissement CA), `profil_entreprise` / `profils_entreprises` (identité + dernier bilan + `bilans_outline` + BODACC, pannes partielles dites, lot de 20), `compact_icpe` / `compact_rubriques` (rubriques énergie en tête). Réduit les données, jamais les avertissements. | — |

```python
from france_opendata import EntreprisesClient, DvfClient
EntreprisesClient().search(query="SCI", code_postal="94500", naf=["68.20A"])
DvfClient().stats(code_commune="94017")
# bâti d'une parcelle (géométrie GeoJSON du cadastre) → emprise au sol, CES réel
BdTopoClient().bati_parcelle(parcelle_geometry, contenance_m2=2493)
# Sit@del : download du fichier national puis itération normalisée filtrée
from france_opendata.sitadel import RID_LOGEMENTS
c = SitadelClient()
c.download(RID_LOGEMENTS, "/tmp/logements.csv")
permis = list(c.iter_permis("/tmp/logements.csv", kind="logements", depts={"94"}))
```

## Clé Sirene (optionnelle)

Seul `SireneClient` (SIRET / siège précis) nécessite une clé INSEE. **Tout le reste fonctionne sans
clé** — pour les données société, `EntreprisesClient` (recherche-entreprises) couvre l'essentiel.

Obtenir la clé (gratuite) :
1. Créer un compte sur le **portail API de l'INSEE** : https://portail-api.insee.fr/
2. Souscrire à l'API **« Sirene »** (catalogue) et générer une **clé d'intégration**.
3. La fournir via l'environnement ou le constructeur :

```bash
export SIRENE_API_KEY="votre_cle"
```
```python
from france_opendata import SireneClient
SireneClient().get_siret("39860733300059")      # lit SIRENE_API_KEY depuis l'env
SireneClient(api_key="…").get_headquarters("398607333")
```

> **Catalogue complet** (toutes les sources par domaine, vue « grosse maille » + candidats à brancher) : [`docs/catalogue.md`](docs/catalogue.md).

Dépend de `requests` uniquement. Consommé par `ogic-foncier-mcp` et `oto-cli`.
