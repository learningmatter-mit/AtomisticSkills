"""
Calculate the intrinsic electrochemical stability window of one specific phase.

The window is computed for the exact entry you name, never for another polymorph
of the same formula, and a metastable phase has no equilibrium window unless the
Zhu et al. (2015) pseudo-stability convention is requested with --pseudo-stability.

Usage:
    # Materials Project DFT energies (live query, needs MP_API_KEY)
    python calculate_ecw.py --mp-id mp-985583 --mobile-ion Li

    # The same from a local export of MP entries (no network)
    python calculate_ecw.py --mp-id mp-985583 --snapshot mp_entries_Li-P-S.json.gz

    # Your own energies (e.g. MLIP-relaxed), one consistent energy surface
    python calculate_ecw.py --entries energies.json --target-id target --mobile-ion Li

Requirements:
    - Environment: cpu (run with: venv/run cpu python ...)
    - Required packages: pymatgen (mp-api only for a live --mp-id query)
"""

import argparse
import json
import sys
from pathlib import Path

from monty.serialization import loadfn
from pymatgen.analysis.phase_diagram import (
    GrandPotentialPhaseDiagram,
    PDEntry,
    PhaseDiagram,
)
from pymatgen.core import Composition, Element

# Phases this close to the hull (meV/atom) count as on it: an MLIP-relaxed target
# and its database duplicate typically differ by ~0.01 meV/atom of numerical noise.
DEFAULT_HULL_TOLERANCE_MEV = 0.1


def _products(pd: PhaseDiagram, target, mobile: Element, mu: float) -> list[str]:
    """Reduced formulas of the phases the target decomposes into at chemical potential mu."""
    gpd = GrandPotentialPhaseDiagram(pd.all_entries, {mobile: mu}, pd.elements)
    frozen = Composition(
        {el: amt for el, amt in target.composition.items() if el != mobile}
    )
    if frozen.num_atoms == 0:
        return []
    decomposition = gpd.get_decomposition(frozen)
    return sorted({e.original_entry.reduced_formula for e in decomposition})


def electrochemical_window(pd: PhaseDiagram, target, mobile_ion: str = "Li") -> dict:
    """
    Intrinsic electrochemical window of ``target`` against mobile_ion/mobile_ion+.

    The target is tracked by identity in the grand-potential phase diagram at the
    midpoint of every chemical-potential band from
    ``PhaseDiagram.get_transition_chempots`` (Zhu, He & Mo, ACS Appl. Mater.
    Interfaces 7, 23685 (2015)). Voltages follow V = -(mu - mu_ref).

    Args:
        pd: PhaseDiagram whose ``all_entries`` contains ``target`` and every
            competing phase, all on one consistent energy surface.
        target: The entry to evaluate (must be an element of ``pd.all_entries``).
        mobile_ion: Symbol of the mobile ion (default: Li).

    Returns:
        Dictionary with ``energy_above_hull_meV_atom``, the closed-system
        ``decomposition``, ``reduction_voltage_V``, ``oxidation_voltage_V`` and
        ``window_width_V`` (all None when the target is never a stable phase of
        the open system) and ``reduction_products`` / ``oxidation_products``
        (phases formed just past each limit).
    """
    mobile = Element(mobile_ion)
    if not any(entry is target for entry in pd.all_entries):
        raise ValueError(
            "target must be one of the entries used to build the phase diagram"
        )
    if mobile not in target.composition:
        raise ValueError(
            f"{target.composition.reduced_formula} contains no {mobile_ion}"
        )

    decomposition, e_above_hull = pd.get_decomp_and_e_above_hull(
        target, allow_negative=True
    )
    result = {
        "target_formula": target.composition.reduced_formula,
        "mobile_ion": mobile_ion,
        "energy_above_hull_meV_atom": max(0.0, float(e_above_hull)) * 1000.0,
        "decomposition": sorted({e.reduced_formula for e in decomposition}),
        "reduction_voltage_V": None,
        "oxidation_voltage_V": None,
        "window_width_V": None,
        "reduction_products": None,
        "oxidation_products": None,
    }

    # Descending; mus[0] is the elemental reference (0 V vs mobile_ion/mobile_ion+).
    mus = list(pd.get_transition_chempots(mobile))
    mu_ref = pd.el_refs[mobile].energy_per_atom
    bands = list(zip(mus, mus[1:]))
    stable_bands = []
    for hi, lo in bands:
        gpd = GrandPotentialPhaseDiagram(
            pd.all_entries, {mobile: (hi + lo) / 2}, pd.elements
        )
        if any(e.original_entry is target for e in gpd.stable_entries):
            stable_bands.append((hi, lo))
    if not stable_bands:
        return result
    top, bottom = stable_bands[0][0], stable_bands[-1][1]
    if any(abs(a[1] - b[0]) > 1e-9 for a, b in zip(stable_bands, stable_bands[1:])):
        raise RuntimeError("target is stable in disconnected chemical-potential bands")

    i_top = bands.index(stable_bands[0])
    i_bottom = bands.index(stable_bands[-1])
    # Just past the reduction limit lies the next band up in mu (absent at 0 V);
    # just past the oxidation limit, the next band down or the open region below mus[-1].
    mu_reduced = (bands[i_top - 1][0] + bands[i_top - 1][1]) / 2 if i_top > 0 else None
    mu_oxidized = (
        (bands[i_bottom + 1][0] + bands[i_bottom + 1][1]) / 2
        if i_bottom + 1 < len(bands)
        else mus[-1] - 0.5
    )
    result.update(
        reduction_voltage_V=float(mu_ref - top),
        oxidation_voltage_V=float(mu_ref - bottom),
        window_width_V=float(top - bottom),
        reduction_products=[]
        if mu_reduced is None
        else _products(pd, target, mobile, mu_reduced),
        oxidation_products=_products(pd, target, mobile, mu_oxidized),
    )
    return result


def shift_onto_hull(pd: PhaseDiagram, target) -> PDEntry:
    """Zhu et al. (2015) pseudo-stability: a copy of target placed just below the hull."""
    hull_energy = pd.get_hull_energy(target.composition)
    return PDEntry(target.composition, hull_energy - 1e-6, name="pseudo-stable target")


def window_for_entries(
    entries: list,
    target,
    mobile_ion: str,
    pseudo_stability: bool = False,
    hull_tolerance_meV: float = DEFAULT_HULL_TOLERANCE_MEV,
) -> dict:
    """
    Build the phase diagram and evaluate ``target``.

    A target within ``hull_tolerance_meV`` of the hull is evaluated as on the hull
    (shifted onto it, so a near-degenerate duplicate cannot hide it). A target
    further above has no equilibrium window; with ``pseudo_stability`` it is
    shifted onto the hull anyway and the result is flagged.
    """
    pd = PhaseDiagram(entries)
    result = electrochemical_window(pd, target, mobile_ion)
    result["stable"] = result["energy_above_hull_meV_atom"] <= hull_tolerance_meV
    result["pseudo_stability"] = False
    if result["reduction_voltage_V"] is None and (result["stable"] or pseudo_stability):
        shifted = shift_onto_hull(pd, target)
        shifted_result = electrochemical_window(
            PhaseDiagram([*entries, shifted]), shifted, mobile_ion
        )
        for key in (
            "reduction_voltage_V",
            "oxidation_voltage_V",
            "window_width_V",
            "reduction_products",
            "oxidation_products",
        ):
            result[key] = shifted_result[key]
        result["pseudo_stability"] = not result["stable"]
    return result


def load_mp_entries(mp_id: str, snapshot: Path | None) -> list:
    """Entries of the chemical system of mp_id, from a local export or a live query."""
    if snapshot is not None:
        return list(loadfn(snapshot))
    from mp_api.client import MPRester

    with MPRester() as mpr:
        docs = mpr.materials.summary.search(material_ids=[mp_id], fields=["chemsys"])
        if not docs:
            sys.exit(f"Materials Project has no material {mp_id}")
        return mpr.get_entries_in_chemsys(docs[0].chemsys.split("-"))


def material_id(entry) -> str:
    """Materials Project ID of an entry (mp-xxx), independent of its run-type suffix."""
    return str((entry.data or {}).get("material_id") or entry.entry_id)


def load_energy_entries(path: Path) -> list[PDEntry]:
    """Read ``[{"id", "formula", "energy_eV"}, ...]`` (total energies) into PDEntry objects."""
    entries = []
    for row in json.loads(path.read_text()):
        entries.append(
            PDEntry(
                Composition(row["formula"]),
                float(row["energy_eV"]),
                name=str(row["id"]),
            )
        )
    return entries


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--mp-id", help="Materials Project ID of the target (MP DFT energies)"
    )
    source.add_argument(
        "--entries",
        type=Path,
        help='JSON list of {"id", "formula", "energy_eV"} total energies, target included',
    )
    parser.add_argument("--target-id", help="ID of the target row in --entries")
    parser.add_argument(
        "--snapshot",
        type=Path,
        help="Local export of MP entries (monty JSON of ComputedStructureEntry) used instead of a live --mp-id query",
    )
    parser.add_argument(
        "--elements",
        help="Restrict a --snapshot to this chemical system, e.g. Li-P-S (default: elements of the target)",
    )
    parser.add_argument("--mobile-ion", default="Li", help="Mobile ion (default: Li)")
    parser.add_argument(
        "--pseudo-stability",
        action="store_true",
        help="For a metastable target, report the Zhu et al. (2015) window with its energy shifted onto the hull",
    )
    parser.add_argument(
        "--hull-tolerance",
        type=float,
        default=DEFAULT_HULL_TOLERANCE_MEV,
        help=f"Energy above hull (meV/atom) still treated as on the hull (default: {DEFAULT_HULL_TOLERANCE_MEV})",
    )
    parser.add_argument(
        "--output", type=Path, help="Write the result as JSON to this path"
    )
    args = parser.parse_args()

    if args.mp_id:
        entries = load_mp_entries(args.mp_id, args.snapshot)
        targets = [e for e in entries if material_id(e) == args.mp_id]
        if not targets:
            sys.exit(
                f"No thermodynamic entry for {args.mp_id}; refusing to substitute another polymorph"
            )
        target = targets[0]
        allowed = (
            set(args.elements.split("-"))
            if args.elements
            else {str(el) for el in target.composition}
        )
        entries = [e for e in entries if {str(el) for el in e.composition} <= allowed]
        label = args.mp_id
    else:
        if not args.target_id:
            parser.error("--entries requires --target-id")
        entries = load_energy_entries(args.entries)
        targets = [e for e in entries if e.name == args.target_id]
        if len(targets) != 1:
            sys.exit(
                f"Expected exactly one entry with id {args.target_id!r}, found {len(targets)}"
            )
        target = targets[0]
        label = args.target_id

    result = {
        "target_id": label,
        **window_for_entries(
            entries, target, args.mobile_ion, args.pseudo_stability, args.hull_tolerance
        ),
    }
    result["competing_entry_count"] = len(entries) - 1

    ion = args.mobile_ion
    print(
        f"Target {label} ({result['target_formula']}): E_hull = {result['energy_above_hull_meV_atom']:.2f} meV/atom"
    )
    if result["reduction_voltage_V"] is None:
        print(
            f"No equilibrium stability window: decomposes to {', '.join(result['decomposition'])}"
        )
        if not args.pseudo_stability:
            print(
                "(Use --pseudo-stability for the Zhu et al. 2015 window of a metastable phase.)"
            )
    else:
        tag = (
            " [pseudo-stability, shifted onto hull]"
            if result["pseudo_stability"]
            else ""
        )
        print(
            f"Window: [{result['reduction_voltage_V']:.3f}, {result['oxidation_voltage_V']:.3f}] V vs {ion}/{ion}+{tag}"
        )
        print(
            f"  reduction products: {', '.join(result['reduction_products']) or '(stable against ' + ion + ' metal)'}"
        )
        print(f"  oxidation products: {', '.join(result['oxidation_products'])}")
    if args.output:
        args.output.write_text(json.dumps(result, indent=2) + "\n")
        print(f"Saved {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
