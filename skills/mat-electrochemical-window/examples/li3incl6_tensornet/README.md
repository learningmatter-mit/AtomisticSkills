# Li₃InCl₆ Electrochemical Window on a TensorNet Energy Surface

## Goal
Compute the intrinsic electrochemical window of the halide solid electrolyte Li₃InCl₆ (Materials Project `mp-676109`, 60-atom cell) on one consistent MLIP energy surface (Route B of the skill), and compare it with the Materials Project DFT window (Route A) and a published first-principles window.

## Instructions

Run from the repository root.

1. **Competing phases**: every Li–In–Cl entry within 0.1 eV/atom of Materials Project's hull (33 phases), plus the supplied structure as `target.cif`. To reproduce offline, replace the live query by `--snapshot skills/mat-electrochemical-window/examples/li3incl6_tensornet/mp_entries_Cl-In-Li.json.gz` (the export saved by this run, database release 2026.09.28).
   ```bash
   venv/run cpu python skills/mat-stability/scripts/query_mp_hull.py \
       --formula Cl-In-Li \
       --target_structure skills/mat-electrochemical-window/examples/li3incl6_tensornet/Li3InCl6.cif \
       --max_e_above_hull 0.1 \
       --save_snapshot mp_entries_Cl-In-Li.json.gz \
       --output hull_structures/
   ```

2. **Relax all 34 structures** with `TensorNet-PES-MatPES-PBE-2025.2` (cell and positions, FIRE, `fmax` = 0.01 eV/Å; all converged, 76 s on one GPU):
   ```bash
   venv/run mlip python -m src.mcp_server.cli matgl \
       load_model model_name=TensorNet-PES-MatPES-PBE-2025.2 \
       relax_structure structure_data=hull_structures fmax=0.01 steps=1000 relax_cell=true output_dir=relaxed
   ```

3. **Window of the target**:
   ```bash
   venv/run cpu python skills/mat-stability/scripts/compute_ehull.py \
       --hull_manifest hull_structures/hull_entries.json --relaxed_dir relaxed/ \
       --target_id target --calculate_ecw --mobile_ion Li --output Li3InCl6_stability_ecw.json
   ```
   The relaxed total energies are stored in [energies.json](energies.json), so the window can be recomputed without relaxing:
   ```bash
   venv/run cpu python skills/mat-electrochemical-window/scripts/calculate_ecw.py \
       --entries skills/mat-electrochemical-window/examples/li3incl6_tensornet/energies.json --target-id target
   ```

4. **Route A for comparison** (Materials Project's GGA/GGA+U/r2SCAN energies with MP2020 corrections):
   ```bash
   venv/run cpu python skills/mat-electrochemical-window/scripts/calculate_ecw.py --mp-id mp-676109
   ```

## Results

| Source | $V_{\text{red}}$ (V) | $V_{\text{ox}}$ (V) | Reduction products | Oxidation products |
| :--- | ---: | ---: | :--- | :--- |
| TensorNet-PES-MatPES-PBE-2025.2, relaxed ([ecw_tensornet.json](ecw_tensornet.json)) | 2.439 | 3.804 | InCl₂, LiCl | Cl₂, InCl₃ |
| Materials Project DFT ([ecw_mp.json](ecw_mp.json)) | 2.657 | 4.322 | InCl₂, LiCl | Cl₂, InCl₃ |
| Wang et al., arXiv:2412.02433 (DFT) | 2.47 | 4.34 | — | — |

Li₃InCl₆ lies on the TensorNet hull (E_hull = 0), and both energy surfaces give the same decomposition reactions. The reduction limit agrees with the published value to 0.03 V. The oxidation limit is 0.5 V lower on the MLIP surface because it is set by Cl₂ evolution, and uncorrected PBE (the MatPES training functional) overbinds the Cl₂ molecule; Materials Project's MP2020 scheme corrects the Cl anion and gas energies, which is why Route A and the literature agree there. Treat MLIP oxidation limits that involve gas-phase anions (Cl₂, O₂, F₂) with that bias in mind.

## Reference
- Wang, C.-M., Hsu, C.-H., Yang, J.-S., Tsai, P.-C. et al. "Ab initio Study on Lithium Anode Interface Instability and Stabilization of Superionic Li₃InCl₆ and Li₆PS₅Cl Solid Electrolytes". [arXiv:2412.02433](https://arxiv.org/abs/2412.02433) (2024).

## 3D Structures
- [Li3InCl6.cif](Li3InCl6.cif)
