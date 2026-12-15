"""Download plan data for a main plan and its subplans."""

import argparse
import os
from pathlib import Path

from ..plan_data_load_common import (
    OUTPUT_FORMATS,
    add_download_arguments,
    create_apis,
    download_to_file,
    find_scenario,
    get_plan_schema,
    list_main_plan_and_subplans,
    require_plan_items,
    resolve_download_options,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan-id", help="Main plan ID; defaults to PLAN_ID in .env")
    parser.add_argument("--scenario-id", help="Scenario UUID to use on each plan; defaults to SCENARIO_ID")
    parser.add_argument("--format", choices=OUTPUT_FORMATS, default="csv")
    parser.add_argument("--plan-items", help="Comma-separated item IDs; required unless PLAN_ITEMS is set")
    parser.add_argument("--output-dir", default="plan-and-subplans-export")
    add_download_arguments(parser)
    args = parser.parse_args()

    model_api, data_api = create_apis()
    main_plan_id = args.plan_id or os.getenv("PLAN_ID")
    if not main_plan_id:
        parser.error("Set --plan-id or PLAN_ID in .env")
    scenario_id = args.scenario_id or os.getenv("SCENARIO_ID")
    if not scenario_id:
        parser.error("Set --scenario-id or SCENARIO_ID in .env")

    extension, accept = OUTPUT_FORMATS[args.format]
    options = resolve_download_options(args)
    failures = []
    for plan in list_main_plan_and_subplans(model_api, main_plan_id):
        plan_id = plan.uuid
        try:
            selected_scenario_id = find_scenario(plan, scenario_id)
            plan_items = require_plan_items(get_plan_schema(model_api, plan_id), args.plan_items)
            destination = Path(args.output_dir) / f"{plan_id}.{extension}"
            download_to_file(
                data_api,
                plan_id,
                selected_scenario_id,
                plan_items,
                destination,
                accept,
                **options,
            )
            print(f"Downloaded {plan.display_name or plan_id} ({plan_id}) -> {destination}")
        except Exception as error:
            failures.append((plan_id, str(error)))
            print(f"Download failed for {plan.display_name or plan_id} ({plan_id}): {error}")

    if failures:
        print("Main plan and subplans download completed with failures:")
        for plan_id, message in failures:
            print(f"- {plan_id}: {message}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
