# Five categories and reduced branch layout

The repository is organized by purpose without moving formal experiment paths.
`provenance/repository_inventory.json` assigns every tracked file to one of the
five categories below. This avoids breaking archived paths and model identities.

| Category | Main locations | Retained purpose |
|---|---|---|
| Algorithm | `src/lias/`, `pyproject.toml`, `examples/`, `tests/`, `standalone/` | One maintained implementation and one complete downloadable source ZIP |
| Experiments | `runtime/` | Formal experiment entry points, frozen configurations/models and required source versions |
| Results | `data/`, `output/`, `paper_figures/` | Measured evidence, statistics, training inputs, evaluation records and manuscript assets |
| Analysis and reproduction | `tools/`, analysis scripts in `data/` and `output/` | Portable checks, source-table reproduction and result analysis |
| Documentation and provenance | `README.md`, `docs/`, `provenance/` | Environment, interpretation, identities, artifact index and preservation ledger |

## Removed duplication

* The expanded `standalone/lias/` tree is generated instead of committed. Its ZIP
  is retained for direct delivery; `src/lias/` remains the canonical source.
* The 46,503,857-byte uncompressed `BC_evidence.json` is omitted. All readers now
  read the existing `BC_evidence.json.gz`. Before removal, the two decoded JSON
  objects were verified identical. Serialized whitespace differs, so both the
  old byte identity and the shared canonical JSON identity are recorded in the
  cleanup ledger. No run, measurement or counter feature was dropped.
* The 68 early notebooks/scripts in `legacy/` and `historical_analysis/` are stored
  byte-for-byte in `runtime/history_sources.tar.gz`, with original paths and
  SHA256 values recorded in `provenance/cleanup_20261206.json`. Restore if needed:

```bash
python tools/restore_history.py
```

Restored directories are ignored by Git. The restoration command checks every
member and refuses to overwrite locally changed files. To inspect them elsewhere,
use `--output PATH`.

## Intentionally retained

Different `runtime/` versions, calibration/verification records and apparently
duplicate model files remain when they belong to frozen experiment snapshots.
These establish which implementation produced a result. Identical bytes alone
do not make an experiment dependency disposable. Large frame and request-summary
records remain because they support independent result checks.

Recomputed B/C tables now go to `reproduced/BC_revision_20261124/` by default,
so analysis does not overwrite the published summaries. Use `--output-dir PATH`
for another destination. The source-evidence checksum in a newly generated
summary identifies the current compressed publication copy; recorded historical
summary identities remain intact.

Historical provenance lists continue to describe the original assembly paths.
The cleanup ledger maps files that are now archive members or represented by
compressed evidence; `provenance/release_manifest.json` describes current delivery
paths. Git retains the pre-cleanup commit identified in the cleanup ledger.

Local environments, caches, builds, reproduced plots and the old untracked source
ZIP are ignored and not delivered in this branch. Existing local copies may still
be present; ignored files are not included in the repository inventory.

## Checks

```bash
python tools/verify_layout.py
python tools/validate_release.py
python -m unittest discover -s tests -v
python tools/verify_experiment_data.py
python tools/reproduce.py
python output/BC_revision_20261124/analyze_bc.py
```

Install the root package first (`python -m pip install -e .`) and use repository
requirements for analysis dependencies. Some historical hardware scripts require
external machines and assets; see HARDWARE.md and KNOWN_GAPS.md.

Validation on December 6, 2026 used a clean staged export, without restored
historical directories, generated standalone source or the omitted plaintext
evidence. All 18 core tests passed. The archive's 68 members passed byte checks
and restoration; all 15 independent ZIP tests passed after installation in a new
environment. Verification reproduced 15,120 classifier predictions and checked
189 joint runs (63 triplets). Portable figures and the 60-run B/C analysis ran
successfully. Recomputed B/C values equal the published summary, excluding the
version-specific source-copy checksum. All published-file hashes remained valid.
