---
name: mat-electrochemical-window
description: Calculate the intrinsic electrochemical stability window (ECW) of a material, and the phases it decomposes into at each limit, from Materials Project or MLIP phase diagrams.
metadata:
  category: [materials]
  venv: [cpu, mlip]
---

# Electrochemical Stability Window (ECW) Calculation

<!-- mcp-tools-note -->
> [!NOTE]
> Steps written `server.tool` are MCP tool calls: `matgl.relax_structure` is the `relax_structure`
> tool of the `matgl` server (`mcp__matgl__relax_structure`, or
> `mcp__plugin_atomistic-skills_matgl__relax_structure` when installed as a plugin).
> Without a connected server, run the same tools from the shell. Tools named in
> one command share a process, so a model loaded by `load_model` stays loaded:
>
> ```bash
> ${CLAUDE_SKILL_DIR}/../../venv/run mlip python -m src.mcp_server.cli matgl relax_structure key=value
> ```

## Goal
To determine the intrinsic electrochemical stability window of a specific phase against a mobile-ion electrode (e.g. Li/Li⁺): the reduction limit $V_{\text{red}}$ and oxidation limit $V_{\text{ox}}$ between which the phase is a stable phase of the grand-potential phase diagram open to the mobile ion, together with the phases it decomposes into just beyond each limit.

This implements the zero-Kelvin thermodynamic approach for solid electrolytes of
*Zhu, Y., He, X. & Mo, Y. "Origin of Outstanding Stability in the Lithium Solid Electrolyte Materials: Insights from Thermodynamic Analyses Based on First-Principles Calculations". ACS Appl. Mater. Interfaces 7, 23685–23693 (2015).*

## Methodology

1. **Closed-system hull**: build a `PhaseDiagram` from the target and every competing phase of its chemical system (all elemental, binary, ternary, ... subsystems), all on one energy surface.
2. **Chemical-potential bands**: `PhaseDiagram.get_transition_chempots(Li)` gives the $\mu_{\text{Li}}$ values where the open-system phase equilibria change. At the midpoint of each band a `GrandPotentialPhaseDiagram` is built and the **target entry itself** (tracked by identity, not by formula) is checked for stability.
3. **Voltage scale**: the contiguous stable bands map to voltages through $V = -(\mu_{\text{Li}} - \mu_{\text{Li}}^{0})$, where $\mu_{\text{Li}}^{0}$ is the energy per atom of Li metal on the same energy surface.
4. **Decomposition products**: the grand-potential decomposition of the target in the band just above $\mu$ of the reduction limit (lithiation) and just below the oxidation limit (delithiation).

A phase above the hull is not a stable phase at any $\mu_{\text{Li}}$, so it has **no equilibrium window** (`null`). Zhu et al. instead report a *pseudo-stability* window for metastable phases by shifting their energy onto the hull; that is available as an explicit option and is flagged in the output.

## Instructions

Choose the energy source first. The two routes must never be mixed in one phase diagram.

### Route A — Materials Project DFT energies (a known MP material)

```bash
${CLAUDE_SKILL_DIR}/../../venv/run cpu python ${CLAUDE_SKILL_DIR}/scripts/calculate_ecw.py \
    --mp-id mp-985583 \        # β-Li3PS4; the exact MP entry is used, never another polymorph
    --mobile-ion Li \
    --output Li3PS4_ecw_mp.json
```

- Uses MP's GGA/GGA+U/r2SCAN mixed thermo entries (with MP2020 corrections) for the target's chemical system. Needs `MP_API_KEY`.
- `--snapshot mp_entries.json.gz` reads a local export of MP entries instead of querying (no network). `--elements Li-P-S` restricts a snapshot that covers a larger chemical system.
- `--pseudo-stability` reports the Zhu et al. window for a metastable target.

### Route B — One MLIP energy surface (any structure: a new candidate, a specific polymorph, a relaxed or doped cell)

1. **Collect competing phases** with the [mat-stability](../mat-stability/SKILL.md) query script. Pass the structure you want evaluated with `--target_structure`; it is saved as `target.cif` and evaluated as-is.
   ```bash
   ${CLAUDE_SKILL_DIR}/../../venv/run cpu python ${CLAUDE_SKILL_DIR}/../mat-stability/scripts/query_mp_hull.py \
       --formula "Cl-In-Li" \                 # exactly the elements of the target
       --target_structure Li3InCl6.cif \
       --max_e_above_hull 0.1 \               # eV/atom; keep MP-metastable phases (see Constraints)
       --save_snapshot mp_entries_Cl-In-Li.json.gz \
       --output hull_structures/
   ```
   Offline, replace the live query with `--snapshot <local MP export>` (a monty JSON list of `ComputedStructureEntry`, e.g. one written by `--save_snapshot`). Entries outside `--formula` are dropped.

2. **Relax every structure, target included, with the same MLIP and settings** (cell and positions):
   ```bash
   matgl.load_model(model_name="TensorNet-PES-MatPES-PBE-2025.2")
   matgl.relax_structure(
       structure_data="hull_structures/",   # every CIF in the directory
       relax_cell=True,
       fmax=0.01,                            # eV/Å; tight, the hull is sensitive to meV/atom
       steps=1000,
       output_dir="relaxed/"
   )
   ```
   Check that every structure converged. If you relax with your own ASE loop instead, keep one model, one optimizer setting and a variable-cell filter for all phases.

3. **Compute the window** for the exact target:
   ```bash
   ${CLAUDE_SKILL_DIR}/../../venv/run cpu python ${CLAUDE_SKILL_DIR}/../mat-stability/scripts/compute_ehull.py \
       --hull_manifest hull_structures/hull_entries.json \
       --relaxed_dir relaxed/ \
       --target_id target \
       --calculate_ecw --mobile_ion Li \
       --output Li3InCl6_stability_ecw.json
   ```
   or, from a JSON list of `{"id", "formula", "energy_eV"}` total energies computed any other way:
   ```bash
   ${CLAUDE_SKILL_DIR}/../../venv/run cpu python ${CLAUDE_SKILL_DIR}/scripts/calculate_ecw.py \
       --entries energies.json --target-id target --mobile-ion Li --output ecw.json
   ```

### Output

`calculate_ecw.py --output` writes `energy_above_hull_meV_atom`, `stable`, `reduction_voltage_V`, `oxidation_voltage_V`, `window_width_V` (all `null` without an equilibrium window), `reduction_products`, `oxidation_products`, the closed-system `decomposition`, and `pseudo_stability` (true only when a metastable target was shifted onto the hull on request). A target within `--hull-tolerance` (default 0.1 meV/atom) of the hull counts as on it, so an MLIP-relaxed target is not hidden by its own database duplicate.

## Examples

### Example 1: Reproducing Zhu et al. (2015) Table 1 from Materials Project (Route A)

```bash
${CLAUDE_SKILL_DIR}/../../venv/run cpu python ${CLAUDE_SKILL_DIR}/examples/literature_reproduction/reproduce_table1.py
```

The reduction limits match Table 1; oxidation limits are 0.1–0.3 V higher because Materials Project's MP2020 corrections changed the anion (S, O₂) reference energies since 2015. See [examples/literature_reproduction](examples/literature_reproduction/README.md).

### Example 2: Li₃InCl₆ on a TensorNet energy surface (Route B)

Full query → relax → window pipeline for the halide electrolyte Li₃InCl₆: [2.44, 3.80] V on `TensorNet-PES-MatPES-PBE-2025.2` against [2.66, 4.32] V from Materials Project DFT and [2.47, 4.34] V in the literature. The oxidation limit shows the uncorrected-PBE Cl₂ overbinding the MLIP inherits. See [examples/li3incl6_tensornet](examples/li3incl6_tensornet/README.md).

## Constraints

- **One energy surface**: every entry in the phase diagram must come from the same source. Materials Project energies carry GGA/GGA+U/r2SCAN mixing corrections; an MLIP predicts its own energies. Combining an MLIP target with MP competitors (or the reverse) gives a meaningless window. For MLIPs trained on MP's mixed GGA/GGA+U data see [mat-dft-mixing-functionals](../mat-dft-mixing-functionals/SKILL.md).
- **Relax on the MLIP surface**: MP geometries are DFT minima, not MLIP minima. Single points on them put each phase a different, uncontrolled distance above its MLIP minimum; relax cell and positions of every phase with the same model and settings.
- **Phase coverage**: include every subsystem of the target's chemical system (for Li₃PS₄: Li, P, S, Li–P, Li–S, P–S and Li–P–S phases) and nothing outside it; phases with other elements change the thermodynamic problem. Phases that are metastable on MP's hull can be stable on the MLIP hull and set a limit, so keep them (`--max_e_above_hull` ≥ 0.1 eV/atom, or all phases when affordable).
- **Evaluate the given structure**: the window belongs to a specific entry. Do not replace it by the lowest-energy polymorph of its formula; other polymorphs stay in the diagram as competitors.
- **Metastable phases**: above the hull there is no equilibrium window. Report it as such, or request `--pseudo-stability` explicitly and say so.
- **Mobile-ion reference**: the elemental Li phase must be in the diagram and computed on the same energy surface as everything else.
- **Convergence**: limits are set by meV/atom differences, and soft molecular crystals (S₈, P₄S₉, Cl₂) relax slowly; loose force criteria can change which phase is the decomposition product. Use `fmax` ≤ 0.02 eV/Å (0.01 preferred) and confirm convergence.
- **Known MLIP bias**: PBE-trained MLIPs carry uncorrected PBE errors for gas-phase anions (Cl₂, O₂), which shift oxidation limits set by gas evolution (Example 2).
- **Environments**: queries and phase-diagram analysis run in `cpu`; MLIP relaxations run in `mlip` (or `fairchem`).

## References
- Zhu, Y., He, X. & Mo, Y. "Origin of Outstanding Stability in the Lithium Solid Electrolyte Materials: Insights from Thermodynamic Analyses Based on First-Principles Calculations". *ACS Appl. Mater. Interfaces* 7, 23685–23693 (2015). [DOI: 10.1021/acsami.5b07517](https://doi.org/10.1021/acsami.5b07517)
- Wang, C.-M., Hsu, C.-H., Yang, J.-S., Tsai, P.-C. et al. "Ab initio Study on Lithium Anode Interface Instability and Stabilization of Superionic Li₃InCl₆ and Li₆PS₅Cl Solid Electrolytes". [arXiv:2412.02433](https://arxiv.org/abs/2412.02433) (2024).

---

**Author:** Bowen Deng
**Contact:** [GitHub @learningmatter-mit](https://github.com/learningmatter-mit)
