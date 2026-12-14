"""
Chaîne complète diag360 : exécution de tous les indicateurs puis fusion.

Lance dans l'ordre :
  1. diag360.bpe_indicators        (i171, i174)
  2. diag360.cartosante_indicators (i064, i067, i068, i069)
  3. diag360.tdf_indicators (i034, i043, ...)
  4. diag360.merge_outputs         (fusion des CSV, sauf --no-merge)

Chaque module est exécuté avec gestion d'erreur indépendante : un échec
sur un jeu d'indicateurs n'interrompt pas les suivants, mais le code de
sortie reflète le nombre d'échecs (utile en CI/cron).

Exemples:
  uv run diag360-run-all                 # tout + fusion
  uv run diag360-run-all i171 i064       # sélection + fusion
  uv run diag360-run-all --no-merge      # tout, sans fusion
  uv run diag360-run-all --only bpe      # un seul module

uv run diag360-run-all --format xlsx        # tout en xlsx
uv run diag360-run-all --format both        # csv + xlsx partout
uv run diag360-merge --format both

uv run diag360-merge --format xlsx        # re-fusionner sans relancer les indicateurs

maj script : 19/11/2026
"""

import argparse
import sys
from logging import getLogger
from pathlib import Path

from diag360 import (
    bpe_indicators,
    cartosante_indicators,
    tdf_indicators,
    i173_indicators,
    i166_indicators,
    i175_indicators,
)
from diag360.paths import PROCESSED_DIR, ensure_dirs
from diag360.utils.files import OUTPUT_FORMATS
from diag360.utils.logger import configure_logging

logger = getLogger(__name__)

# Ordre d'exécution : module -> préfixes d'IDs qu'il sait traiter.
MODULES = [
    ("bpe", bpe_indicators),
    ("cartosante", cartosante_indicators),
    ("tdf", tdf_indicators),
    ("i173", i173_indicators),
    ("i166", i166_indicators),
    ("i175", i175_indicators),
]


def module_handles(module, ident: str) -> bool:
    """Vrai si le module connaît cet identifiant d'indicateur."""
    if hasattr(module, "INDICATORS"):
        inds = module.INDICATORS
    else:
        inds = module.FINAL_IDS
    idents = set(inds) if isinstance(inds, dict) else {i.ident for i in inds}
    return ident in idents
    return False


def forward_flags(args: argparse.Namespace) -> list[str]:
    """Options communes à propager telles quelles aux sous-modules."""
    return ["-d"] if args.debug else []


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Exécute tous les indicateurs diag360 puis fusionne les sorties"
    )
    parser.add_argument(
        "indicators", nargs="*", help="IDs d'indicateurs (défaut : tous)"
    )
    parser.add_argument(
        "--only",
        choices=[name for name, _ in MODULES],
        help="restreindre à un seul module d'indicateurs",
    )
    parser.add_argument(
        "--no-merge", action="store_true", help="ne pas lancer la fusion finale"
    )
    parser.add_argument(
        "--outdir",
        type=Path,
        default=None,
        help="Répertoire de sortie pour le merge (défaut : data/processed)",
    )
    parser.add_argument(
        "--format",
        choices=OUTPUT_FORMATS,
        default="csv",
        help="format de sortie pour le merge",
    )
    parser.add_argument(
        "--debug",
        "-d",
        action="store_true",
        default=False,
        help="Enable the debug mode",
    )
    args = parser.parse_args(argv)

    ensure_dirs()
    outdir = args.outdir or PROCESSED_DIR
    outdir.mkdir(parents=True, exist_ok=True)

    configure_logging("DEBUG" if args.debug else "INFO")

    passthrough = forward_flags(args)
    failures: list[str] = []

    for name, module in MODULES:
        if args.only and name != args.only:
            continue

        # Ne passe au module que les IDs qu'il gère.
        selection = [i for i in args.indicators if module_handles(module, i)]
        if args.indicators and not selection:
            continue

        logger.info("=== Module : %s ===", name)
        try:
            module.main([*selection, *passthrough])
        except Exception:
            logger.exception("Échec du module %s", name)
            failures.append(name)

    if not args.no_merge:
        if args.only:
            logger.info("\n--only spécifié : fusion ignorée")
        else:
            from diag360 import merge_indicators

            logger.info("=== Module : merge ===")
            merge_args = [
                "--format",
                args.format,
                *(["--outdir", str(args.outdir)] if args.outdir else []),
                *passthrough,
            ]
            try:
                merge_indicators.main(merge_args)
            except Exception:
                logger.exception("Échec de la fusion")
                failures.append("merge")

    if failures:
        logger.error("\nTerminé avec échecs: %s", failures)
        sys.exit(1)
    logger.info("\nTerminé sans erreur.")


if __name__ == "__main__":
    main()
