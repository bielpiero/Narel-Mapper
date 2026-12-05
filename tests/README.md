# Tests and experimental evidence

All testing code and scientific experiment launchers are under `tests/`.

- `unit/`, `integration/`, `regression/`, `robustness/`: offline tests
- `scalability/`: synthetic validation/performance experiments
- `scenarios/`: recorded M1–M4 prompt definitions (not human-verified ground truth)
- `runners/`: complete LLM campaign and former root scripts
- `ablations/`: paired deterministic guard replay
- `baselines/`: independent baseline registration; full implementations **pending**
- `evaluation/`: trace audits and templates for human annotations
- `outputs/`: generated experiment outputs; Git-ignored
- `fixtures/`: reference inputs and protocols

Run from the NAREL-Mapper root:

```powershell
python -m pytest -q
python tests/runners/run_campaign.py --repo . --suite quick
python tests/runners/run_campaign.py --repo . --suite pilot --out tests/outputs/pilot_01
python tests/runners/run_campaign.py --repo . --suite heavy --runs 3 --out tests/outputs/heavy_01
```

See `TEST_PLAN.md`. The suite does not infer a truthful instruction success rate
from the guard's `accept` decision, nor mistake replay for independent baselines.
