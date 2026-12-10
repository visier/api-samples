# Planning Data Round Trips

These examples download plan data, validate it against a target plan, and upload only when `--apply` is supplied. They use the Data Out dependencies and the shared `.env` file in the parent `plan-data-load` directory.

From this directory, install the requirements and run an example:

```bash
pip install -r requirements.txt
python round_trip_plan_data.py
```

The shared upload settings are `METHOD` and `CALCULATION`; defaults are `SKIP_ERRORS` and `NONE`. Both scripts accept `--method` and `--calculation`, which override `.env` for that run. Downloads use `PERIOD_START`, `PERIOD_END`, `CURRENCY`, `SANITIZE_FORMULAS`, and `TARGET_TENANT_ID`, with matching CLI options (`--period-start`, `--period-end`, `--currency`, `--sanitize-formulas` / `--no-sanitize-formulas`, and `--target-tenant-id`). Currency and target tenant are also sent on round-trip uploads. See the [Data Out README](../data-out/README.md) for parameter details.

## One-plan round trip

`round_trip_plan_data.py` downloads the source data, maps it to the target schema, submits it to target `VALIDATE`, and uses the selected shared `METHOD` only when `--apply` is supplied and validation succeeds. Applying a full file replaces target values for the submitted rows and items. For another plan, provide its plan and scenario IDs:

```bash
python round_trip_plan_data.py \
  --source-plan-id SOURCE_PLAN_UUID --source-scenario-id SOURCE_SCENARIO_UUID \
  --target-plan-id TARGET_PLAN_UUID --target-scenario-id TARGET_SCENARIO_UUID
```

This supports main plan to same plan, main plan to a structurally similar main plan, subplan to its parent, subplan to another main plan, and a subplan to a subplan in another tree. The script compares source and target schemas, fills target levels omitted from the source CSV using the source plan's `planContext`, and writes columns in target schema order. For a required target level missing from both source columns and `planContext`, provide a unique target schema display name:

```bash
--segment-member Job_Family.Job_Family="Individual Contributor 1"
```

If schema cannot determine a missing target member, the script stops instead of guessing. Server-side validation remains the final check before upload.

The one-cell patch mode finds a source row whose period and segment keys also exist in the target, reads the target's current numeric value, and increments it. Only that row and item are changed:

```bash
python round_trip_plan_data.py \
  --source-plan-id SOURCE_PLAN_UUID --source-scenario-id SOURCE_SCENARIO_UUID \
  --target-plan-id TARGET_PLAN_UUID --target-scenario-id TARGET_SCENARIO_UUID \
  --single-cell-patch --increment-item Headcount_And_Cost_Planning.Headcount \
  --increment-by 1 --apply --output out/headcount-patch.csv
```

## Plan-tree round trip

`round_trip_plan_tree.py` walks a main plan and its descendants, downloads each accessible plan, and validates plans whose metadata indicates an editable state. Closed, unopened, and otherwise non-writable subplans are downloaded but skipped for validation. The script can optionally increment the first numeric value for a selected item in each writable plan. Tree uploads require `--apply`:

```bash
python round_trip_plan_tree.py --plan-items ITEM_ID --output-dir out/tree
```

Subplan status is a candidate editability signal; server-side `VALIDATE` remains authoritative. The sample catches per-plan failures and continues, including the known Japan HR Recruiting download failure documented in the [Data Out run report](../data-out/DATA_OUT_RUN_REPORT.md).
