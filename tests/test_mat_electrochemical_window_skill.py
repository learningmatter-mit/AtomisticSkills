"""Synthetic regressions for the electrochemical-window and stability-query skill scripts."""

import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest
from pymatgen.analysis.phase_diagram import PDEntry, PhaseDiagram
from pymatgen.core import Composition, Element, Lattice, Structure
from pymatgen.entries.computed_entries import ComputedStructureEntry
from scipy.optimize import linprog


pytestmark = pytest.mark.base

ROOT = Path(__file__).resolve().parents[1]
ECW_SCRIPT = ROOT / "skills/mat-electrochemical-window/scripts/calculate_ecw.py"
QUERY_SCRIPT = ROOT / "skills/mat-stability/scripts/query_mp_hull.py"
EHULL_SCRIPT = ROOT / "skills/mat-stability/scripts/compute_ehull.py"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ECW = _load("calculate_ecw", ECW_SCRIPT)
QUERY = _load("query_mp_hull", QUERY_SCRIPT)
EHULL = _load("compute_ehull", EHULL_SCRIPT)


def _entry(formula, energy_per_atom, name=None):
    comp = Composition(formula)
    return PDEntry(comp, energy_per_atom * comp.num_atoms, name=name or formula)


def _li_p_s():
    """Toy Li-P-S diagram with Li3PS4 on the hull."""
    return [
        _entry("Li", -1.9),
        _entry("S", -4.1),
        _entry("P", -5.4),
        _entry("Li2S", -4.133),
        _entry("Li3P", -3.175),
        _entry("P2S5", -4.62),
        _entry(
            "Li3PS4", -4.406, name="target"
        ),  # 60 meV/atom below the Li2S-P2S5 tie line
    ]


def _supporting_plane_bounds(entries, target, mobile="Li"):
    """Independent window: extreme mu_Li over chemical potentials that keep target on the hull."""
    pd = PhaseDiagram(entries)
    elements = list(pd.elements)
    ref = np.array([pd.el_refs[el].energy_per_atom for el in elements])

    def row(entry):
        x = (
            np.array([entry.composition[el] for el in elements])
            / entry.composition.num_atoms
        )
        return x, entry.energy_per_atom - x @ ref

    a_ub, b_ub = zip(*(row(e) for e in entries))
    a_eq, b_eq = row(target)
    unit = np.eye(len(elements))[elements.index(Element(mobile))]
    out = []
    for sign in (-1, 1):
        res = linprog(
            sign * unit,
            A_ub=a_ub,
            b_ub=b_ub,
            A_eq=[a_eq],
            b_eq=[b_eq],
            bounds=[(None, None)] * len(elements),
            method="highs",
        )
        out.append(-res.x[elements.index(Element(mobile))])
    return tuple(out)


def test_binary_window_is_analytic():
    """Li2S is stable against Li metal and oxidizes to S at -dH/2 per Li."""
    entries = [_entry("Li", -2.0), _entry("S", -4.0), _entry("Li2S", -3.5)]
    result = ECW.window_for_entries(entries, entries[2], "Li")
    assert result["stable"] is True
    assert result["reduction_voltage_V"] == pytest.approx(0.0, abs=1e-12)
    assert result["oxidation_voltage_V"] == pytest.approx(1.25)
    assert result["reduction_products"] == []
    assert result["oxidation_products"] == ["S"]


def test_ternary_window_matches_supporting_plane_and_products():
    """Grand-potential bands agree with an independent chemical-potential LP."""
    entries = _li_p_s()
    target = entries[-1]
    result = ECW.window_for_entries(entries, target, "Li")
    assert (
        result["reduction_voltage_V"],
        result["oxidation_voltage_V"],
    ) == pytest.approx(_supporting_plane_bounds(entries, target), abs=1e-7)
    assert result["window_width_V"] == pytest.approx(
        result["oxidation_voltage_V"] - result["reduction_voltage_V"]
    )
    assert result["reduction_products"] == ["Li2S", "P"]
    assert result["oxidation_products"] == ["P2S5", "S"]


def test_metastable_polymorph_has_no_window_unless_requested():
    """The evaluated entry is never swapped for a lower-energy polymorph of its formula."""
    entries = _li_p_s()
    stable = entries[-1]
    metastable = _entry("Li3PS4", -4.396, name="gamma")
    entries.append(metastable)

    reference = ECW.window_for_entries(entries, stable, "Li")
    result = ECW.window_for_entries(entries, metastable, "Li")
    assert result["stable"] is False
    assert result["energy_above_hull_meV_atom"] == pytest.approx(10.0)
    assert result["reduction_voltage_V"] is None and result["window_width_V"] is None
    assert result["decomposition"] == ["Li3PS4"]

    pseudo = ECW.window_for_entries(entries, metastable, "Li", pseudo_stability=True)
    assert pseudo["pseudo_stability"] is True
    assert pseudo["reduction_voltage_V"] == pytest.approx(
        reference["reduction_voltage_V"]
    )
    assert pseudo["oxidation_voltage_V"] == pytest.approx(
        reference["oxidation_voltage_V"]
    )


def test_near_degenerate_duplicate_does_not_hide_target():
    """A database copy 0.01 meV/atom lower must not erase the target's window."""
    entries = _li_p_s()
    target = entries[-1]
    reference = ECW.window_for_entries(entries, target, "Li")
    entries.append(_entry("Li3PS4", -4.406 - 1e-5, name="duplicate"))
    result = ECW.window_for_entries(entries, target, "Li")
    assert result["stable"] is True and result["pseudo_stability"] is False
    assert result["reduction_voltage_V"] == pytest.approx(
        reference["reduction_voltage_V"], abs=1e-4
    )
    assert result["oxidation_voltage_V"] == pytest.approx(
        reference["oxidation_voltage_V"], abs=1e-4
    )


def test_entries_cli_writes_json(tmp_path):
    """--entries/--target-id runs offline and writes the window and products."""
    rows = [
        {"id": e.name, "formula": e.composition.formula, "energy_eV": e.energy}
        for e in _li_p_s()
    ]
    energies = tmp_path / "energies.json"
    energies.write_text(json.dumps(rows))
    output = tmp_path / "ecw.json"
    subprocess.run(
        [
            sys.executable,
            str(ECW_SCRIPT),
            "--entries",
            str(energies),
            "--target-id",
            "target",
            "--output",
            str(output),
        ],
        check=True,
        capture_output=True,
    )
    result = json.loads(output.read_text())
    assert result["target_id"] == "target"
    assert result["competing_entry_count"] == 6
    assert 0 < result["reduction_voltage_V"] < result["oxidation_voltage_V"]


def _cse(formula, energy_per_atom, mid):
    """ComputedStructureEntry with MP-style data (Element-keyed, which plain JSON rejects)."""
    species = [str(el) for el, n in Composition(formula).items() for _ in range(int(n))]
    coords = [[i / len(species)] * 3 for i in range(len(species))]
    structure = Structure(Lattice.cubic(5.0), species, coords)
    return ComputedStructureEntry(
        structure,
        energy_per_atom * len(structure),
        entry_id=f"{mid}-GGA",
        data={"material_id": mid, "oxidation_states": {Element("Li"): 1.0}},
    )


def test_query_selects_chemical_system_and_hull_window(tmp_path):
    """A snapshot is cut to the requested subsystems and to the MP e_above_hull window."""
    entries = [
        _cse("Li", -1.9, "mp-1"),
        _cse("S", -4.1, "mp-2"),
        _cse("Li2S", -3.0, "mp-3"),
        _cse("LiS", -2.9, "mp-4"),  # metastable on this hull
        _cse("Cl", -1.8, "mp-5"),  # outside Li-S
        _cse("LiCl", -3.4, "mp-6"),
    ]
    snapshot = tmp_path / "snap.json.gz"
    QUERY.save_snapshot(entries, snapshot)
    loaded = QUERY.loadfn(snapshot)
    assert {e.entry_id for e in loaded} >= {"mp-1-GGA", "mp-6-GGA"}

    stable = QUERY.select_entries(loaded, ["Li", "S"], 0.0)
    assert {QUERY.material_id(e) for e, _ in stable} == {"mp-1", "mp-2", "mp-3"}
    everything = QUERY.select_entries(loaded, ["Li", "S"], float("inf"))
    assert {QUERY.material_id(e) for e, _ in everything} == {
        "mp-1",
        "mp-2",
        "mp-3",
        "mp-4",
    }


def test_compute_ehull_uses_exact_target_id():
    """compute_ehull evaluates the named structure, not the lowest polymorph of its formula."""
    entries = [_as_computed(e) for e in _li_p_s()]
    entries.append(_as_computed(_entry("Li3PS4", -4.396, name="gamma")))
    result = EHULL.compute_hull_analysis(entries, calculate_ecw=True, target_id="gamma")
    assert result["target_id"] == "gamma"
    assert result["energy_above_hull_meV"] == pytest.approx(10.0)
    assert result["ecw"]["reduction_voltage_V"] is None


def _as_computed(entry):
    from pymatgen.entries.computed_entries import ComputedEntry

    return ComputedEntry(entry.composition, entry.energy, entry_id=entry.name)
