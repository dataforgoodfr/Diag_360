# Diag360

Collecte et agrégation d'indicateurs territoriaux français à l'échelle des **EPCI** (établissements publics de coopération intercommunale), destinés à alimenter le diagnostic diag360.

Chaque indicateur est produit par un script qui interroge une source publique (INSEE, Cartosanté, ODDetT…), agrège les données au niveau EPCI, contrôle la complétude contre le référentiel EPCI, et écrit un CSV standardisé dans `data/processed/`.

## Indicateurs disponibles

- [indicateurs.md](indicateurs.md)

## Installation

Le projet utilise [uv](https://docs.astral.sh/uv/) pour la gestion des dépendances et l'environnement.

```bash
# installer uv (une fois)
curl -LsSf https://astral.sh/uv/install.sh | sh      # Windows PowerShell : voir docs uv

# installer le projet et ses dépendances (crée .venv + uv.lock)
uv sync
```

Python ≥ 3.10 requis. Dépendances principales : `pandas`, `requests`, `openpyxl`, `xlsxwriter`.

## Utilisation

Chaque famille d'indicateurs a son entry point, plus deux commandes transverses :

```bash
uv run diag360-bpe                      # indicateurs BPE (i171, i174)
uv run diag360-cartosante               # indicateurs APL Cartosanté (i064, i067, i068, i069)
uv run diag360-solar                    # puissance solaire installée par habitant (i176)
uv run diag360-solar --commune          # calcul à la maille communale
uv run diag360-tdf                      # indicateurs Territoires du Futur (i034, i043, i044, i049, i054, i085, i108, i110)

uv run diag360-run-all                  # tous les indicateurs + fusion
uv run diag360-run-all i171 i064        # sélection (routée vers le bon module)
uv run diag360-run-all --only bpe       # un seul module
uv run diag360-run-all --no-merge       # sans fusion finale
uv run diag360-run-all -d               # logs DEBUG, propagés aux modules
uv run diag360-run-all --format xlsx    # fusion en XLSX (csv|xlsx|both)

uv run diag360-merge --format xlsx           # re-fusionner sans relancer les indicateurs
uv run diag360-merge --outdir data/merged    # specifie output directory (default: data/processed)
```

Tous les entry points acceptent une liste d'IDs d'indicateurs pour n'en traiter que quelques-uns (`uv run diag360-bpe i174`), et le flag `-d` pour les logs détaillés (formes de DataFrames, aperçus, millésimes).

Sortie non nulle (1) si un module a échoué ; code 2 en cas d'arguments invalides. Adapté à l'exécution planifiée (cron, CI).

### Logging

Par défaut les scripts loggent en `INFO` (progression, avertissements). Le mode `-d` active `DEBUG` : formes des DataFrames, aperçus, millésimes utilisés. Les avertissements (EPCIs manquants, millésimes divergents, repli de millésime de population) sont visibles au niveau par défaut.

### Répertoire de données

La racine est déduite de l'emplacement du code, sauf si la variable d'environnement `DIAG360_ROOT` est définie (utile pour rediriger si tests) :

```bash
DIAG360_ROOT=/tmp/test-diag360 uv run diag360-bpe
```

Arborescence :

```
data/
├─ raw/          # fichiers sources téléchargés (référentiels, exports API, zips INSEE)
├─ processed/    # sorties : <id_indicateur>.csv
└─ merged/       # sorties fichiers de fusion
```

Les téléchargements sont ignorés si le fichier existe déjà ; supprimez le fichier de `data/raw/` pour forcer un re-téléchargement.

## Format des sorties

Chaque indicateur écrit `data/processed/<id>.csv` avec le schéma standard :

| colonne          | type | contenu                                   |
|------------------|------|-------------------------------------------|
| `id_epci`        | str  | code SIREN de l'EPCI (ou Paris 75056)      |
| `id_indicateur`  | str  | ex. `i171`                                 |
| `valeur_brute`   | num  | valeur de l'indicateur                     |
| `annee`          | int  | millésime des données                      |

La fusion produit deux fichiers supplémentaires :

- `Diag360_9_indics_2026-11-21.csv`  — concaténation de tous les indicateurs, export csv ;
- `Diag360_9_indics_2026-11-21.xlsx` — concaténation de tous les indicateurs, export xlsx ;

La fusion ignore silencieusement les fichiers au schéma non conforme.

## Architecture

```
src/diag360/
├─ paths.py                    # racine du projet, RAW_DIR / PROCESSED_DIR (env : DIAG360_ROOT)
├─ bpe_indicators.py           # config BPE (INDICATORS) + CLI
├─ cartosante_indicators.py    # config Cartosanté + CLI
├─ solar_indicators.py         # puissance solaire installée + CLI
├─ tdf_indicators.py           # config Territoires du Futur + CLI
├─ merge_indicators.py         # fusion + CLI
├─ run_all.py                  # orchestration + fusion
└─ utils/
   ├─ files.py                 # opérations génériques (download, extraction zip, etc)
   ├─ sources.py               # chargement des sources externes (référentiels EPCI/EPT, population, etc)
   ├─ checks.py                # contrôles qualité (check_missing_epci)
   └─ logger.py                # configuration du logging
```

Principes :

- **un module par source de données**, piloté par une config déclarative (dataclass + table d'indicateurs) ;
- **schéma de sortie unique** (`id_epci, id_indicateur, valeur_brute, annee`) — tout indicateur qui s'y conforme alimente automatiquement la fusion ;
- **contrôles explicites** plutôt que pertes silencieuses : contrôle des EPCIs manquants, détection de doublons, replis de millésime annoncés en `warning` ;

## Ajouter un indicateur

Ajouter un module : créer `src/diag360/<source>_indicators.py` avec un `main(argv: list[str] | None = None)`, déclarer l'entry point dans `pyproject.toml` `[project.scripts]`, l'ajouter à `MODULES` dans `run_all.py`, puis `uv sync`.

Si d'autres librairies sont nécessaires: `uv add <lib_name>`, puis `uv lock`

Ouvrir une PR avec le code additionnel.

```bash
uv run diag360-<source>                   # tous les indicateurs
uv run diag360-<source> iXXX iYYY         # une sélection

uv run diag360-run-all --no-merge --only <source> -d             # execution du module, tous les indicateurs
uv run diag360-run-all --no-merge --only <source> -d iXXX iYYY   # execution du module, une sélection
```

## Développement

```bash
uv run ruff check                     # lint (groupe dev)
uv sync --reinstall-package diag360   # après modification de pyproject.toml
uv run diag360-run-all --no-merge --only bpe -d   # test rapide d'un module
```

## Sources & licences

- INSEE — Statistiques locales / API Melodi, BPE : <https://statistiques-locales.insee.fr/> · <https://api.insee.fr/>
- Cartosanté : <https://cartosante.atlasante.fr/>
- ODRÉ / Écolab — Puissance solaire installée : <https://www.data.gouv.fr/datasets/puissance-solaire-installee>
- data.gouv.fr — référentiels EPCI et communes

Vérifier les conditions de réutilisation des données auprès de chaque producteur.
