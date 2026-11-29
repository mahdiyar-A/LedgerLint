"""Regenerate docs/RULES.md from the rule registry (python scripts/gen_rules_doc.py)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from engine.rules import REGISTRY, SRC  # noqa: E402

head = f"""# Rule catalog

LedgerLint runs {len(REGISTRY)} deterministic rules. Each rule has a basis type and a cited source. *Blocking* rules stop a ready export until they are resolved, accepted with a note, or the affected journal is withheld. Heuristic rules raise questions; they never prove an error on their own.

Basis types: **principle** (double-entry / trial balance / normal balance), **standard** (auditing standard or established close practice), **data_contract** (canonical schema), **heuristic** (statistical signal), **destination** (QuickBooks Online Canada profile).

Generated from `engine/rules.py` by `scripts/gen_rules_doc.py` (the registry is the source of truth; `GET /api/rules` and the in-app Rules catalog show the same data).

| ID | Group | Rule | Severity | Blocking | Basis | Needs | Source |
|---|---|---|---|---|---|---|---|
"""
rows = [f"| {r.id} | {r.group} | {r.title} | {r.severity} | {'yes' if r.blocking else 'no'} | {r.basis_type} | {', '.join(n for n in r.needs)} | {SRC.get(r.source, r.source)} |"
        for r in REGISTRY.values()]
open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "RULES.md"), "w").write(head + "\n".join(rows) + "\n")
print(len(REGISTRY), "rules")
