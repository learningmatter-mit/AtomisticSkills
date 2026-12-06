---
name: mat-stability
description: Calculate the thermodynamic stability and energy above the convex hull (E_hull) of a material at 0K.
metadata:
  category: [materials]
  venv: [cpu, mlip]
---

# Stability Calculation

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
To determine the thermodynamic stability of a material at 0K by computing the energy above the convex hull ($E_{hull}$) using pymatgen phase diagram analysis with structures from Materials Project.

> [!TIP]
> **Finite Temperature Stability**: While this skill focuses on 0K stability (potential energy), you can construct a finite-temperature phase diagram by replacing potential energies with **Free Energies** ($G = U + F_{\text{vib}}$) calculated from the [mat-qha-thermal-expansion](../../skills/qha-thermal-expansion/SKILL.md) skill.
>
> **Electrochemical Stability**: The phase diagram constructed here can be seamlessly reused to calculate the material's electrochemical window (ECW) against a specific mobile ion (e.g., Li/Li+). See the [mat-electrochemical-window](../mat-electrochemical-window/SKILL.md) skill for detailed methods.

## Instructions

1.  **Select Level of Theory**: Choose the target accuracy level for stability calculations.
    - **Recommended**: r2SCAN-level foundation potentials for high accuracy
    - **Options**: `TensorNet-MatPES-r2SCAN-v2025.1-PES` (MatGL) or `MACE-MH-1` with `matpes_r2scan` head
    - See [ml-foundation-potentials](../../skills/ml-foundation-potentials/SKILL.md) for detailed guidance

    **Note**: r2SCAN shows high accuracy for predicting thermodynamic stability (MAE 80 meV/atom for formation energies vs PBE's 175 meV/atom)[^1]. Using r2SCAN-trained potentials ensures consistency with Materials Project's r2SCAN entries.

    [^1]: Kingsbury, R. et al. "Performance comparison of r2SCAN and SCAN metaGGA density functionals for solid materials via an automated, high-throughput computational workflow" *Physical Review Materials* **6**, 013801 (2022). [DOI: 10.1103/PhysRevMaterials.6.013801](https://doi.org/10.1103/PhysRevMaterials.6.013801)

2.  **Query Materials Project Hull**: Retrieve the competing phases in the target material's chemical space.
    ```bash
    ${CLAUDE_SKILL_DIR}/../../venv/run cpu python ${CLAUDE_SKILL_DIR}/scripts/query_mp_hull.py \
        --formula "Li-Fe-P-O" \
        --target_structure LiFePO4_candidate.cif \  # optional: the exact structure to evaluate
        --thermo_type "R2SCAN" \
        --max_e_above_hull 0.1 \                    # eV/atom above MP's hull (default 0: MP-stable only)
        --output hull_structures/
    ```

    This script will:
    - Query Materials Project for every entry in the chemical space (all elemental, binary, ... subsystems)
    - Keep the phases within `--max_e_above_hull` of Materials Project's own hull
    - Save one CIF per phase, plus `target.cif` for `--target_structure` (other polymorphs stay as competitors)
    - Write `hull_structures/hull_entries.json`

    Without network access, `--snapshot <file>` reads a local export of MP entries (a monty JSON list of
    `ComputedStructureEntry`, as returned by `MPRester.get_entries_in_chemsys`) instead of querying;
    `--save_snapshot <file>` writes such an export during a live query. A snapshot covering a larger
    chemical system is cut to `--formula`.

3.  **Relax All Structures**: Perform structural relaxation on all hull structures using the same MLIP.
    ```bash
    # (if using MatGL)
    matgl.load_model(model_name="TensorNet-MatPES-r2SCAN-v2025.1-PES")
    matgl.relax_structure(
        structure_data="hull_structures/",  # Pass directory containing all CIF files
        relax_cell=True,
        fmax=0.02,
        steps=500,
        output_dir="relaxed/"
    )
    ```

    The MCP tool will automatically:
    - Process all CIF files in `hull_structures/`
    - Create individual subdirectories in `relaxed/` for each structure
    - Save energies to `relaxed_energy.txt` files for compute_ehull.py

    **Critical**: Use the **same MLIP and settings** for all relaxations to ensure energy consistency.

4.  **Construct Convex Hull & Calculate Stability**: Build a pymatgen phase diagram using the relaxed energies.
    ```bash
    ${CLAUDE_SKILL_DIR}/../../venv/run cpu python ${CLAUDE_SKILL_DIR}/scripts/compute_ehull.py \
        --hull_manifest hull_structures/hull_entries.json \
        --relaxed_dir relaxed/ \
        --target_id target \          # the --target_structure; or --target_material LiFePO4 for its lowest polymorph
        --calculate_ecw \
        --mobile_ion Li \
        --output stability_analysis.json
    ```

    The script will:
    - Read relaxed structures and energies from each subdirectory
    - Create `ComputedEntry` objects for pymatgen
    - Construct the convex hull using `PhaseDiagram`
    - Calculate $E_{hull}$ for the target material
    - (Optional) If `--calculate_ecw` is provided, calculate the intrinsic Electrochemical Stability Window ($V_{red}$, $V_{ox}$ and the decomposition products at each limit) against the specified `--mobile_ion`. A metastable target has no equilibrium window unless `--pseudo_stability` is passed; see [mat-electrochemical-window](../mat-electrochemical-window/SKILL.md).

5.  **Interpret Stability**: Assess the thermodynamic stability based on $E_{hull}$ (energy above hull in meV/atom):
    - **$E_{hull} = 0$ meV/atom**: **STABLE** - On the convex hull, thermodynamically stable
    - **$0 < E_{hull} \leq 50$ meV/atom**: **METASTABLE** - May be synthesizable under kinetic control
    - **$E_{hull} > 50$ meV/atom**: **UNSTABLE** - Likely to decompose into competing phases

    The decomposition reaction and products are also reported by pymatgen.

## Examples

### Example 1: Integrated Stability and ECW Pipeline for Li3PS4
```bash
# Step 1: Query Materials Project hull in Li-P-S space
${CLAUDE_SKILL_DIR}/../../venv/run cpu python ${CLAUDE_SKILL_DIR}/scripts/query_mp_hull.py \
    --formula "Li-P-S" \
    --thermo_type "R2SCAN" \
    --output hull_structures/

# Step 2: Batch relax all structures with MatGL r2SCAN
matgl.relax_structure(
    structure_data="hull_structures/",
    relax_cell=True,
    model_name="TensorNet-MatPES-r2SCAN-v2025.1-PES",
    fmax=0.05,
    steps=20,
    output_dir="relaxed/"
)

# Step 3: Compute Integrated Stability and ECW
${CLAUDE_SKILL_DIR}/../../venv/run cpu python ${CLAUDE_SKILL_DIR}/scripts/compute_ehull.py \
    --hull_manifest hull_structures/hull_entries.json \
    --relaxed_dir relaxed/ \
    --target_material Li3PS4 \
    --calculate_ecw \
    --mobile_ion Li \
    --output Li3PS4_stability_ecw.json
```

We also provide a stored record of this example run in `examples/li3ps4_stability/`.

## Constraints

- **Energy Consistency**: All structures (target + hull phases) MUST be relaxed with the **same MLIP model and settings**. Mixing different MLIPs will produce incorrect E_hull values.
- **Level of Theory**: Use r2SCAN-trained foundation potentials (e.g., `MACE-MH-1 matpes_r2scan`) for better accuracy and consistency with Materials Project.
- **Convergence Criterion**: Use `fmax ≤ 0.02 eV/Å` for all relaxations. Inconsistent convergence criteria will introduce systematic errors.
- **Chemical Space**: The query must include ALL elements in the target material. For example, for LiFePO4, query "Li-Fe-P-O" not just "Li-Fe-P".
- **Hull Completeness**: Ensure all competing phases are included. Missing hull phases will lead to underestimated E_hull (false negatives for instability). A phase above Materials Project's DFT hull can still be on the MLIP hull; when the MLIP hull is the quantity of interest, raise `--max_e_above_hull` (0.1 eV/atom, or `inf` for every phase).
- **Never Mix Energy Sources**: Do not combine Materials Project DFT energies (which include GGA/GGA+U/r2SCAN mixing corrections) with MLIP energies in one phase diagram. Use the MP structures as starting points and recompute every phase, target included, with the MLIP.
- **Exact Target**: `--target_material` selects the lowest-energy entry of a formula; use `--target_structure` with `--target_id target` to evaluate a particular structure.
- **Hull Reuse**: If calculating the stability of multiple different structures in the same chemical space, we should reuse the hull instead of relaxing them again.
- **Stability Thresholds**:
  - $E_{hull} = 0$ meV/atom: **Stable**
  - $0 < E_{hull} \leq 50$ meV/atom: **Metastable**
  - $E_{hull} > 50$ meV/atom: **Unstable**
- **Phase Diagram Construction**: For full phase diagram visualization and competing phase analysis, see the separate phase-diagram skill (to be developed).
- **Energy Input**: Use **TOTAL POTENTIAL ENERGY** for all entries in `pymatgen.analysis.phase_diagram.PhaseDiagram` automatically calculates formation energies by identifying elemental ground states from the provided entries. Do not pass formation energies directly.
- **High-Throughput Self-Competition**: When computing $E_{hull}$ for multiple generated candidates, place all relaxed structures in `relaxed_dir`. `compute_ehull.py` will automatically load all candidates and include them in the `PhaseDiagram` alongside the Materials Project hull reference. This correctly enables generated candidates to thermodynamically compete against each other.
- **DFT Validation**: For publication-quality results, validate E_hull with DFT calculations, especially for materials close to the stability threshold.
---

**Author:** Bowen Deng
**Contact:** [GitHub @learningmatter-mit](https://github.com/learningmatter-mit)
