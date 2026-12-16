# Plan Data Round Trips

These examples use the [Planning Data Load API](https://docs.visier.com/developer/apis/planning/planning-data-load/planning-data-load-api.htm) to download plan data from a source plan, map it to a target plan, validate it, and upload it only when you supply `--apply`. They use the shared `.env` file and the plan item selection and download settings described in the [Download Plan Data README](../download-plan-data/README.md).

## Getting Started

From the repository root, install Python 3.10 or newer and this sample's dependencies:

```bash
python -m pip install -r planning/plan-data-load/download-upload-round-trip/requirements.txt
```

This sample also uses `plan_data_load_common.py` and `.env.example` from the parent `planning/plan-data-load` folder. Download that folder or clone the repository, and run the commands from the repository root.

The examples use the shared upload settings `METHOD` and `CALCULATION`. Defaults are `SKIP_ERRORS` and `NONE`. Override them for one run with `--method` and `--calculation`. Downloads use `PERIOD_START`, `PERIOD_END`, `CURRENCY`, and `TARGET_TENANT_ID`, with matching command-line options. Currency and target tenant are also passed to uploads.

With `SKIP_ERRORS`, valid rows can still be uploaded when other rows fail. The samples show each rejected row with its row number, error code, and message, then exit nonzero if validation or upload reports errors. Already uploaded rows are not rolled back.

Each round trip requires one or more plan item IDs. Set `PLAN_ITEMS` in `.env` or pass `--plan-items` with comma-separated IDs. The selected items must exist in both the source and target plan schemas.

## Usage

### Transfer Data Between Two Plans

For a round trip:
- `SOURCE_PLAN_ID`: Default is `PLAN_ID`.
- `SOURCE_SCENARIO_ID`: Default is `SCENARIO_ID`.
- `TARGET_PLAN_ID`: Default is the source plan.

If the target plan differs, set `TARGET_SCENARIO_ID`. You can also pass `--source-plan-id`, `--source-scenario-id`, `--target-plan-id`, or `--target-scenario-id`; command-line values take precedence over `.env`.

Run a round trip using the plan and scenario IDs in `.env`:

```bash
python -m planning.plan-data-load.download-upload-round-trip.round_trip_plan_data
```

To use different source and target plans, pass their plan and scenario IDs:

```bash
python -m planning.plan-data-load.download-upload-round-trip.round_trip_plan_data \
  --source-plan-id SOURCE_PLAN_UUID --source-scenario-id SOURCE_SCENARIO_UUID \
  --target-plan-id TARGET_PLAN_UUID --target-scenario-id TARGET_SCENARIO_UUID
```

This supports a main plan to itself, a main plan to a similar main plan, a subplan to its parent, a subplan to another main plan, and a subplan under one main plan to a subplan under another main plan. Shared segment levels keep matching member IDs or map by a unique member display name. Target-only levels use the source plan's context or an explicit target member. The script stops before validation when schemas contain extra source levels or a mapping is missing or ambiguous.

```bash
--segment-member Job_Family.Job_Family="Individual Contributor 1"
```

For a one-cell patch, the script finds a source row whose period and segment keys also exist in the target. It reads the target's current value and increments it. Only that row and plan item are changed:

```bash
python -m planning.plan-data-load.download-upload-round-trip.round_trip_plan_data \
  --source-plan-id SOURCE_PLAN_UUID --source-scenario-id SOURCE_SCENARIO_UUID \
  --target-plan-id TARGET_PLAN_UUID --target-scenario-id TARGET_SCENARIO_UUID \
  --single-cell-patch --increment-item Headcount_And_Cost_Planning.Headcount \
  --increment-by 1 --apply --output out/headcount-patch.csv
```

### Transfer Data for a Main Plan and Its Subplans

`round_trip_plan_and_subplans.py` processes a main plan and its subplans, downloads data for each accessible plan, and validates plans whose workflow state allows data updates. It skips plans that are closed, unopened, or otherwise not writable. The main plan defaults to `PLAN_ID`; pass `--plan-id` to choose another main plan. Provide a `--scenario-id` that exists on every plan; unavailable IDs are reported as failures. You can optionally increment the first numeric value for a selected plan item in each writable plan. Uploads require `--apply`:

```bash
python -m planning.plan-data-load.download-upload-round-trip.round_trip_plan_and_subplans --plan-id MAIN_PLAN_UUID --scenario-id SCENARIO_UUID --output-dir out/plan-and-subplans
```

The sample checks plan status as a guide and validates all writable plans before starting uploads. With `--apply`, it uploads each writable plan whose own validation passes; a failure on one plan does not block uploads to the others. It reports row errors by row, code, and message, continues processing other plans, and exits nonzero if validation or upload reports errors. With `SKIP_ERRORS`, accepted rows may already have been uploaded when the script exits nonzero.
