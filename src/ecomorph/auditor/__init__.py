"""ecomorph.auditor：硬件语义图、跨手册电气安全审查与自愈补丁。"""

from .semantic_graph import (
    BoardConstraints,
    ComponentNode,
    HardwareSemanticGraph,
    NetEdge,
    SemanticGraphValidationError,
    is_ground_net,
    load_semantic_graph,
    parse_resistance,
    parse_voltage,
)
from .safety_rules import (
    AuditReport,
    Finding,
    HealingPatch,
    apply_healing_patches,
    audit_semantic_graph,
)

__all__ = [
    "BoardConstraints",
    "ComponentNode",
    "HardwareSemanticGraph",
    "NetEdge",
    "SemanticGraphValidationError",
    "load_semantic_graph",
    "is_ground_net",
    "parse_resistance",
    "parse_voltage",
    "AuditReport",
    "Finding",
    "HealingPatch",
    "audit_semantic_graph",
    "apply_healing_patches",
]
