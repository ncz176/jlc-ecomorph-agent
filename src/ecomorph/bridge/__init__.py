"""JLCEDA Pro / EasyEDA Pro CLI bridge and atomic `.eprj3` transaction guard."""

from .cli_driver import CliResult, LcedaCliDriver
from .detector import EdaInstallation, detect_eda_cli
from .eprj3_extractor import SemanticGraph, extract_semantic_graph_from_eprj3
from .transaction import (
    SnapshotManifest,
    TransactionDiff,
    TransactionGuard,
    TransactionResult,
)

__all__ = [
    "CliResult",
    "EdaInstallation",
    "LcedaCliDriver",
    "SemanticGraph",
    "SnapshotManifest",
    "TransactionDiff",
    "TransactionGuard",
    "TransactionResult",
    "detect_eda_cli",
    "extract_semantic_graph_from_eprj3",
]
