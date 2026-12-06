# Li3PS4 Stability and ECW Calculation Example

This example runs the complete pipeline for the 0 K thermodynamic stability ($E_{hull}$) and the intrinsic electrochemical stability window (ECW) of $\text{Li}_3\text{PS}_4$ on one MLIP energy surface, combining the `mat-stability` and `mat-electrochemical-window` skills.

## Overview
1.  **Query MP Hull**: retrieve the phases on Materials Project's r2SCAN hull of the Li-P-S system (14 structures).
2.  **MLIP Relaxation**: relax all of them (cell and positions, FIRE, `fmax` = 0.01 eV/Å, all converged) with `TensorNet-PES-MatPES-r2SCAN-2025.2`.
3.  **Phase Diagram Construction**: build the convex hull from the relaxed energies, evaluate $E_{hull}$ of $\text{Li}_3\text{PS}_4$ and its window ($V_{red}$, $V_{ox}$) against $\text{Li/Li}^+$.

## Usage

Run from the repository root.

### Step 1: Query Hull
```bash
venv/run cpu python skills/mat-stability/scripts/query_mp_hull.py \
    --formula "Li-P-S" \
    --thermo_type "R2SCAN" \
    --output hull_structures/
```

### Step 2: MLIP Relaxation (MatGL MCP tools, here through the shell fallback)
```bash
venv/run mlip python -m src.mcp_server.cli matgl \
    load_model model_name=TensorNet-PES-MatPES-r2SCAN-2025.2 \
    relax_structure structure_data=hull_structures fmax=0.01 steps=1000 relax_cell=true output_dir=relaxed
```

### Step 3: Compute E_hull and ECW
```bash
venv/run cpu python skills/mat-stability/scripts/compute_ehull.py \
    --hull_manifest hull_structures/hull_entries.json \
    --relaxed_dir relaxed/ \
    --target_material Li3PS4 \
    --calculate_ecw \
    --mobile_ion Li \
    --output stability_analysis.json
```

## Expected Output
[hull_entries.json](hull_entries.json) is the manifest written in Step 1 and [stability_analysis.json](stability_analysis.json) the result of Step 3:

```json
{
  "target_id": "mp-985583",
  "target_formula": "Li3PS4",
  "energy_above_hull_meV": 0.0,
  "stability": "STABLE",
  "num_phases_on_hull": 11,
  "ecw": {
    "reduction_voltage_V": 1.909,
    "oxidation_voltage_V": 2.600,
    "window_width_V": 0.691,
    "reduction_products": ["Li2S", "P"],
    "oxidation_products": ["P2S5", "S"],
    "pseudo_stability": false
  }
}
```

## Comparison with Literature

| Source | $V_{red}$ (V) | $V_{ox}$ (V) | Reduction products | Oxidation products |
| :--- | ---: | ---: | :--- | :--- |
| This example, TensorNet-PES-MatPES-r2SCAN-2025.2 | 1.91 | 2.60 | Li2S, P | P2S5, S |
| Zhu, He & Mo (2015), GGA | 1.71 | 2.31 | — | — |

Li3PS4 is reduced to Li2S + P and oxidized to S + P2S5. Both limits lie 0.2–0.3 V higher on the r2SCAN surface, which binds Li2S and the P–S phases more strongly than the GGA energies of the original study. The intrinsic window is narrow (about 0.7 V), as in the paper: the wide practical window of sulfide electrolytes comes from kinetic passivation, not thermodynamics.

An earlier version of this record relaxed with `fmax=0.05` and `steps=20`, which leaves the molecular P–S and S phases far from their minima and gave a spurious [0.63, 2.23] V window. Converge every relaxation.

## Reference
- Zhu, Y., He, X. & Mo, Y. "Origin of Outstanding Stability in the Lithium Solid Electrolyte Materials: Insights from Thermodynamic Analyses Based on First-Principles Calculations". *ACS Appl. Mater. Interfaces* 7, 23685–23693 (2015). [DOI: 10.1021/acsami.5b07517](https://doi.org/10.1021/acsami.5b07517)
