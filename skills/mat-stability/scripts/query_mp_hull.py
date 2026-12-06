"""
Collect the competing phases of a chemical system from Materials Project.

Every entry whose elements lie in the chemical system (all elemental, binary,
ternary, ... subsystems) is ranked on Materials Project's own hull, and those
within --max_e_above_hull are written out as CIFs plus a hull_entries.json
manifest for relaxation with one MLIP.

Usage:
    # Live query (needs MP_API_KEY); keep a snapshot for reproducibility
    python query_mp_hull.py --formula "Li-P-S" --target_structure my_Li3PS4.cif \
        --max_e_above_hull 0.1 --save_snapshot mp_entries_Li-P-S.json.gz --output hull_structures/

    # Offline, from a local export of Materials Project entries
    python query_mp_hull.py --formula "Li-P-S" --target_structure my_Li3PS4.cif \
        --snapshot mp_entries_Li-P-S.json.gz --output hull_structures/

Requirements:
    - Environment: cpu (run with: venv/run cpu python ...)
    - Required packages: pymatgen (mp-api and MP_API_KEY only for a live query)
"""

import argparse
import json
import math
import os
import sys
from pathlib import Path

from monty.serialization import dumpfn, loadfn
from pymatgen.analysis.phase_diagram import PhaseDiagram
from pymatgen.analysis.structure_matcher import StructureMatcher
from pymatgen.core import Structure

TARGET_ID = "target"


def fetch_entries(elements: list[str], thermo_type: str) -> list:
    """Live query of every Materials Project entry in the chemical system and its subsystems."""
    from mp_api.client import MPRester

    api_key = os.getenv("MP_API_KEY")
    if not api_key:
        sys.exit(
            "MP_API_KEY is not set. Get a key at https://next-gen.materialsproject.org/api "
            "or pass --snapshot with a local export of MP entries."
        )
    with MPRester(api_key) as mpr:
        return mpr.get_entries_in_chemsys(
            elements=elements, additional_criteria={"thermo_types": [thermo_type]}
        )


def json_safe(value):
    """Plain-JSON copy: Element keys become strings and emmet objects (e.g. PotcarSpec) become dicts."""
    if hasattr(value, "as_dict"):
        value = {k: v for k, v in value.as_dict().items() if not k.startswith("@")}
    elif hasattr(value, "model_dump"):
        value = value.model_dump()
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    return value


def save_snapshot(entries: list, path: Path) -> None:
    """Write entries as a monty JSON list of ComputedStructureEntry, loadable with monty.serialization.loadfn."""
    for entry in entries:
        # emmet's EntryID and Element-keyed data do not round-trip without emmet installed
        entry.entry_id = str(entry.entry_id)
        entry.data = json.loads(json.dumps(json_safe(entry.data), default=str))
        entry.parameters = json.loads(
            json.dumps(json_safe(entry.parameters), default=str)
        )
    dumpfn(entries, path)


def material_id(entry) -> str:
    """Materials Project ID of an entry (mp-xxx), independent of its run-type suffix."""
    return str((entry.data or {}).get("material_id") or entry.entry_id)


def select_entries(
    entries: list, elements: list[str], max_e_above_hull: float
) -> list[tuple]:
    """
    Keep entries inside the chemical system within max_e_above_hull of MP's hull.

    Returns (entry, e_above_hull) pairs, one per material, sorted by formula.
    """
    allowed = set(elements)
    inside = [e for e in entries if {str(el) for el in e.composition} <= allowed]
    missing = allowed - {
        str(el) for e in inside for el in e.composition if e.composition.is_element
    }
    if missing:
        sys.exit(f"No elemental reference for {sorted(missing)} in the source entries")
    pd = PhaseDiagram(inside)
    by_material = {}
    for entry in inside:
        e_hull = float(pd.get_e_above_hull(entry, allow_negative=True))
        mid = material_id(entry)
        if e_hull <= max_e_above_hull and (
            mid not in by_material or e_hull < by_material[mid][1]
        ):
            by_material[mid] = (entry, e_hull)
    return sorted(
        by_material.values(),
        key=lambda pair: (pair[0].composition.reduced_formula, pair[1]),
    )


def write_hull_structures(
    selected: list[tuple], target: Structure | None, output_dir: Path, source: dict
) -> dict:
    """Write one CIF per phase (and the target as target.cif) plus hull_entries.json."""
    output_dir.mkdir(parents=True, exist_ok=True)
    matcher = StructureMatcher()
    rows = []
    if target is not None:
        target.to(filename=str(output_dir / f"{TARGET_ID}.cif"))
        rows.append(
            {
                "material_id": TARGET_ID,
                "formula": target.composition.reduced_formula,
                "is_target": True,
                "structure_file": f"{TARGET_ID}.cif",
                "num_atoms": len(target),
            }
        )
    print(f"{'Material ID':<16} {'Formula':<14} {'MP E_hull (meV/atom)':>21}")
    print("-" * 56)
    for entry, e_hull in selected:
        mid = material_id(entry)
        structure = entry.structure
        structure.to(filename=str(output_dir / f"{mid}.cif"))
        same_as_target = (
            target is not None
            and structure.composition.reduced_formula
            == target.composition.reduced_formula
            and matcher.fit(structure, target)
        )
        rows.append(
            {
                "material_id": mid,
                "formula": structure.composition.reduced_formula,
                "is_target": False,
                "matches_target_structure": bool(same_as_target),
                "mp_energy_above_hull_eV_atom": e_hull,
                "structure_file": f"{mid}.cif",
                "num_atoms": len(structure),
            }
        )
        note = "  (same structure as target)" if same_as_target else ""
        print(
            f"{mid:<16} {structure.composition.reduced_formula:<14} {e_hull * 1000:>21.1f}{note}"
        )

    manifest = {**source, "num_structures": len(rows), "hull_entries": rows}
    (output_dir / "hull_entries.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"\nSaved {len(rows)} structures and hull_entries.json to {output_dir}/")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0].strip())
    parser.add_argument(
        "--formula", required=True, help='Chemical system, e.g. "Li-P-S"'
    )
    parser.add_argument(
        "--target_structure",
        type=Path,
        help="Structure file of the material to evaluate; saved as target.cif and kept as-is",
    )
    parser.add_argument(
        "--max_e_above_hull",
        type=float,
        default=0.0,
        help="Keep phases up to this far above MP's hull, eV/atom (default: 0, MP-stable only). "
        "Use 0.1 or more when the MLIP hull may differ from MP's, e.g. for an MLIP electrochemical window.",
    )
    parser.add_argument(
        "--thermo_type",
        default="R2SCAN",
        choices=["GGA_GGA+U", "R2SCAN", "GGA_GGA+U_R2SCAN"],
        help="Materials Project thermo type for a live query (default: R2SCAN)",
    )
    parser.add_argument(
        "--snapshot",
        type=Path,
        help="Local export of MP entries (monty JSON of ComputedStructureEntry); no network or API key needed",
    )
    parser.add_argument(
        "--save_snapshot",
        type=Path,
        help="Also save the raw entries of a live query to this file",
    )
    parser.add_argument(
        "--output", type=Path, default=Path("hull_structures"), help="Output directory"
    )
    args = parser.parse_args()

    elements = sorted(args.formula.split("-"))
    if args.snapshot:
        entries = list(loadfn(args.snapshot))
        source = {"source": str(args.snapshot)}
    else:
        entries = fetch_entries(elements, args.thermo_type)
        source = {"source": "Materials Project API", "thermo_type": args.thermo_type}
        if args.save_snapshot:
            save_snapshot(entries, args.save_snapshot)
            print(f"Saved {len(entries)} raw entries to {args.save_snapshot}")

    target = (
        Structure.from_file(args.target_structure) if args.target_structure else None
    )
    if target is not None and not {str(el) for el in target.composition} <= set(
        elements
    ):
        parser.error(
            f"target {target.composition.reduced_formula} is outside {args.formula}"
        )

    selected = select_entries(entries, elements, args.max_e_above_hull)
    source.update(
        chemical_system="-".join(elements),
        max_e_above_hull_eV_atom=args.max_e_above_hull
        if math.isfinite(args.max_e_above_hull)
        else None,
    )
    write_hull_structures(selected, target, args.output, source)
    return 0


if __name__ == "__main__":
    sys.exit(main())
