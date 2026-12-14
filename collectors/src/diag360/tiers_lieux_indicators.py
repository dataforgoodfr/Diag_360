"""Indicateur i165 : nombre de tiers-lieux ouverts pour 10 000 habitants.

Source : Annuaire national des tiers-lieux (https://api.tiers-lieux.fr).
Référentiel territorial : data/raw/epci_membres.csv.

Méthodologie :
- Sélectionner uniquement les tiers-lieux déclarés « Lieu ouvert ».
- Harmoniser les codes INSEE des arrondissements de Paris, Lyon et Marseille.
- Rattacher les lieux aux collectivités via leur code INSEE communal.
- Exclure les lieux non localisables ou hors du référentiel territorial.
- Calculer, pour chaque collectivité :
  i165 = nombre de tiers-lieux ouverts / population municipale * 10 000.

Les lieux exclus sont conservés dans les fichiers de diagnostic.
Les collectivités sans tiers-lieu recensé et localisé reçoivent la valeur 0.

Exécution :
    uv run diag360-tiers-lieux
    uv run diag360-tiers-lieux --cache
    uv run diag360-run-all --only tiers_lieux --no-merge

Sortie : data/processed/i165.csv
Colonnes : id_epci, id_indicateur, valeur_brute, annee.

L'annuaire est une source évolutive. L'année 2026 correspond à l'année
de référence de l'indicateur et non à un instantané au 31 décembre 2026.
Le bilan enregistre la date du calcul et la date de modification
du cache local, lorsqu'il existe.
"""

from __future__ import annotations

import argparse
import json
import time
import unicodedata
from datetime import datetime, timezone
from logging import getLogger
from pathlib import Path

import pandas as pd
import requests
from diag360.paths import PROCESSED_DIR, RAW_DIR, ensure_dirs
from diag360.utils.checks import check_missing_epci
from diag360.utils.files import save_output
from diag360.utils.logger import configure_logging

logger = getLogger(__name__)

INDICATORS = {"i165": "Nombre de tiers-lieux ouverts pour 10 000 habitants"}

API_LIEUX = "https://api.tiers-lieux.fr"
FIELDS = (
    "id",
    "Identifiant_national",
    "nom_tiers_lieu",
    "adresse_nationale_ville",
    "adresse_nationale_cp",
    "adresse_nationale_insee",
    "etat_du_projet",
)


def normaliser(x: object) -> str:

    x = unicodedata.normalize("NFKD", str(x or "").strip().lower())

    return "".join(c for c in x if not unicodedata.combining(c))


def code(x: object) -> str:

    return str(x or "").strip().replace(".0", "").upper()


def get_json(session: requests.Session, url: str, **kwargs):

    for tentative in range(5):
        try:
            r = session.get(url, timeout=90, **kwargs)

            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(min(3 * 2**tentative, 30))
                continue

            r.raise_for_status()

            return r.json()

        except (requests.Timeout, requests.ConnectionError):
            if tentative == 4:
                raise
            time.sleep(min(3 * 2**tentative, 30))

    raise RuntimeError(f"Impossible de récupérer {url} après 5 tentatives")


def chercher_lieux(
    session: requests.Session,
    cache: Path,
    utiliser_cache: bool,
    inclure_tous_etats: bool = False,
) -> list[dict]:
    """Récupère les tiers-lieux et leurs codes INSEE depuis l'API."""

    if utiliser_cache and cache.exists():
        logger.info("Lecture du cache : %s", cache)
        lieux = json.loads(cache.read_text(encoding="utf-8"))
    else:
        params = {
            "q": "*",
            "limit": 5000,
            "fields": ",".join(FIELDS),
        }

        # Par défaut, sélectionner uniquement les lieux ouverts.
        if not inclure_tous_etats:
            params["etat_projet"] = "Lieu ouvert"

        logger.info("Extraction de l'annuaire national des tiers-lieux")

        reponse = get_json(session, f"{API_LIEUX}/search", params=params)
        lieux = reponse.get("hits")

    if not isinstance(lieux, list):
        raise TypeError("Format inattendu pour les données de l'annuaire")

    if not lieux:
        raise RuntimeError("Aucun tiers-lieu extrait")

    if len(lieux) >= 5000:
        raise RuntimeError(
            "Limite de 5000 atteinte : extraction potentiellement incomplète."
        )

    if any(
        not isinstance(lieu, dict) or not set(FIELDS).issubset(lieu) for lieu in lieux
    ):
        raise ValueError("Champs attendus absents dans les données de l'annuaire")

    if not inclure_tous_etats and any(
        normaliser(lieu["etat_du_projet"]) != "lieu ouvert" for lieu in lieux
    ):
        raise ValueError("La sélection contient des lieux non ouverts")

    if not (utiliser_cache and cache.exists()):
        cache.write_text(
            json.dumps(lieux, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    return lieux


def extraire(bruts: list[dict]) -> pd.DataFrame:
    """Transforme les données de l'annuaire en DataFrame."""

    records = [
        {
            "identifiant": str(
                lieu.get("Identifiant_national") or lieu.get("id") or ""
            ),
            "nom_tiers_lieu": lieu.get("nom_tiers_lieu") or "",
            "ville": lieu.get("adresse_nationale_ville") or "",
            "code_postal": str(lieu.get("adresse_nationale_cp") or ""),
            "code_insee_commune": code(lieu.get("adresse_nationale_insee")),
            "etat_du_projet": str(lieu.get("etat_du_projet") or ""),
        }
        for lieu in bruts
    ]

    df = pd.DataFrame(records)

    if df.identifiant.eq("").any() or df.identifiant.duplicated().any():
        raise ValueError("Identifiant vide ou dupliqué dans les fiches de lieux")

    return df


def calculer(lieux, epci, inclure_tous_etats=False):
    """
    Calcule le nombre de tiers-lieux
    pour 10 000 habitants par collectivité.
    """
    lieux = lieux.copy()
    epci = epci.copy()

    # Préparer les identifiants géographiques
    epci["code_insee"] = epci["code_insee"].map(code)
    epci["siren"] = epci["siren"].map(code)

    if epci[["code_insee", "siren"]].eq("").any().any():
        raise ValueError("Identifiants géographiques manquants")

    if epci.duplicated(["code_insee", "siren"]).any():
        raise ValueError("Doublons commune-EPCI dans le référentiel")

    epci["pop_mun_commune"] = pd.to_numeric(epci["pop_mun_commune"], errors="raise")

    if epci["pop_mun_commune"].isna().any() or (epci["pop_mun_commune"] < 0).any():
        raise ValueError("Population municipale invalide")

    # Population totale de chaque collectivité
    population = (
        epci.groupby("siren", as_index=False)
        .agg(population=("pop_mun_commune", "sum"))
        .rename(columns={"siren": "id_epci"})
    )

    # Par défaut, compter uniquement les lieux explicitement ouverts.
    # Le scénario incluant tous les états reste disponible pour comparaison
    if inclure_tous_etats:
        eligibles = lieux.copy()
    else:
        eligibles = lieux.loc[
            lieux["etat_du_projet"].map(normaliser).eq("lieu ouvert")
        ].copy()

    # Harmoniser les arrondissements de Paris, Marseille et Lyon
    arrondissement_mapping = {
        **{str(i): "75056" for i in range(75101, 75121)},
        **{str(i): "13055" for i in range(13201, 13217)},
        **{str(i): "69123" for i in range(69381, 69390)},
    }

    # Préserver le code d'origine pour les diagnostics
    eligibles["code_insee_original"] = eligibles["code_insee_commune"]

    eligibles["code_insee_commune"] = (
        eligibles["code_insee_commune"].map(code).replace(arrondissement_mapping)
    )

    # Jointure par code INSEE (plusieurs collectivités possibles)
    detail = eligibles.merge(
        epci[["code_insee", "siren"]],
        left_on="code_insee_commune",
        right_on="code_insee",
        how="left",
        validate="many_to_many",
    )

    detail = detail.rename(columns={"siren": "id_epci"})

    # Diagnostiquer les tiers-lieux non rattachés
    detail["motif_non_rattachement"] = ""

    detail.loc[
        detail["code_insee_commune"].eq(""),
        "motif_non_rattachement",
    ] = "code_insee_absent"

    detail.loc[
        detail["code_insee_commune"].ne("") & detail["id_epci"].isna(),
        "motif_non_rattachement",
    ] = "commune_hors_referentiel"

    # Territoires explicitement hors du périmètre EPCI de Diag360
    codes_hors_perimetre = {"97801", "98818"}

    detail.loc[
        detail["code_insee_commune"].isin(codes_hors_perimetre)
        & detail["id_epci"].isna(),
        "motif_non_rattachement",
    ] = "hors_perimetre"

    # Nombre de tiers-lieux par collectivite
    comptes = (
        detail.loc[detail["motif_non_rattachement"].eq("")]
        .groupby("id_epci")["identifiant"]
        .nunique()
        .rename("nombre_tiers_lieux")
        .reset_index()
    )

    # Fusion avec les populations, en conservant toutes les collectivités
    out = population.merge(comptes, on="id_epci", how="left")

    out["nombre_tiers_lieux"] = out["nombre_tiers_lieux"].fillna(0).astype(int)

    if (out["population"] <= 0).any():
        raise ValueError("Population nulle ou négative")

    # Indicateur pour 10 000 habitants
    out["valeur_brute"] = out["nombre_tiers_lieux"] / out["population"] * 10_000

    out["id_indicateur"] = "i165"
    out["annee"] = 2026

    return (
        out[["id_epci", "id_indicateur", "valeur_brute", "annee"]],
        detail,
    )


def main(argv: list[str] | None = None) -> None:
    """Calcule l'indicateur i165 à partir de l'annuaire national."""
    p = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument(
        "indicators",
        nargs="*",
        help="Indicateur à calculer (i165)",
    )
    p.add_argument(
        "--cache",
        action="store_true",
        help="Réutiliser les données de l'annuaire enregistrées localement.",
    )
    p.add_argument(
        "--inclure-tous-etats",
        action="store_true",
        help="Inclure tous les états de lieux (pas seulement ouverts) pour analyse exploratoire.",
    )
    p.add_argument("--debug", "-d", action="store_true")
    args = p.parse_args(argv)

    if argv is None:
        configure_logging("DEBUG" if args.debug else "INFO")

    if args.indicators and args.indicators != ["i165"]:
        p.error("Ce module ne gère que l'indicateur i165")

    ensure_dirs()

    # Repertoires du projet
    raw_dir = RAW_DIR / "tiers_lieux"
    raw_dir.mkdir(parents=True, exist_ok=True)

    # Référentiel territorial
    epci = pd.read_csv(
        RAW_DIR / "epci_membres.csv",
        dtype={"siren": str, "code_insee": str},
    )

    # Extraction de l'annuaire national
    cache = raw_dir / (
        "annuaire_tous_etats.json"
        if args.inclure_tous_etats
        else "annuaire_ouverts.json"
    )

    with requests.Session() as session:
        session.headers.update(
            {
                "User-Agent": "Diag360-i165/1.0 (analyse open-data)",
                "Accept": "application/json",
            }
        )

        brut = chercher_lieux(
            session,
            cache,
            args.cache,
            inclure_tous_etats=args.inclure_tous_etats,
        )

    logger.info("Lieux extraits de l'annuaire : %d", len(brut))

    lieux = extraire(brut)

    lieux.to_csv(
        raw_dir / "annuaire_detail.csv",
        index=False,
        encoding="utf-8-sig",
    )

    # Calcul de l'indicateur
    resultats, detail = calculer(
        lieux,
        epci,
        inclure_tous_etats=args.inclure_tous_etats,
    )

    # Diagnostic de rattachement
    detail.to_csv(
        raw_dir / "tiers_lieux_rattachements.csv",
        index=False,
    )

    non_rattaches = detail.loc[detail["motif_non_rattachement"].ne("")].copy()

    problemes_localisation = non_rattaches.loc[
        non_rattaches["motif_non_rattachement"] != "hors_perimetre"
    ]

    nb_problemes_localisation = problemes_localisation["identifiant"].nunique()

    nb_hors_perimetre = non_rattaches.loc[
        non_rattaches["motif_non_rattachement"] == "hors_perimetre",
        "identifiant",
    ].nunique()

    non_rattaches.to_csv(
        raw_dir / "tiers_lieux_non_rattaches.csv",
        index=False,
    )

    # Un lieu peut appartenir à plusieurs collectivités.
    # Compter les identifiants uniques, pas les lignes de jointure.
    nb_non_rattaches = non_rattaches["identifiant"].nunique()

    nb_rattaches = detail.loc[
        detail["motif_non_rattachement"].eq(""),
        "identifiant",
    ].nunique()

    bilan = {
        "date_calcul_utc": datetime.now(timezone.utc).isoformat(),
        "date_cache_utc": datetime.fromtimestamp(
            cache.stat().st_mtime,
            tz=timezone.utc,
        ).isoformat(),
        "source": API_LIEUX,
        "annee_indicateur": 2026,
        "filtre_api": None if args.inclure_tous_etats else "Lieu ouvert",
        "nombre_lieux_source": len(brut),
        "nombre_lieux_eligibles": (
            len(lieux)
            if args.inclure_tous_etats
            else int(lieux["etat_du_projet"].map(normaliser).eq("lieu ouvert").sum())
        ),
        "nombre_lieux_rattaches": nb_rattaches,
        "nombre_lieux_non_rattaches": nb_non_rattaches,
        "nombre_collectivites": len(resultats),
        "nombre_lieux_hors_perimetre": nb_hors_perimetre,
        "nombre_lieux_sans_localisation": nb_problemes_localisation,
        "rattachement_incomplet": bool(nb_problemes_localisation),
    }

    (raw_dir / "bilan.json").write_text(
        json.dumps(bilan, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    logger.info("Bilan :\n%s", json.dumps(bilan, indent=2, ensure_ascii=False))

    # Contrôles finaux
    check_missing_epci(resultats)

    if len(resultats) != epci["siren"].nunique():
        raise ValueError("Nombre de collectivités incorrect.")

    if resultats["id_epci"].duplicated().any():
        raise ValueError("Identifiants EPCI dupliqués.")

    # Export standard Diag360
    save_output(resultats, PROCESSED_DIR / "i165")

    logger.info("Collectivités : %d", len(resultats))
    logger.info("Valeurs manquantes : %d", resultats["valeur_brute"].isna().sum())
    logger.debug(
        "Statistiques descriptives :\n%s",
        resultats["valeur_brute"].describe(),
    )


if __name__ == "__main__":
    main()
