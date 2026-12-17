"""Download one plan scenario as CSV or JSON Lines."""

import argparse
import os

from ..plan_data_load_common import (
    OUTPUT_FORMATS,
    create_apis,
    add_download_arguments,
    download_to_file,
    get_plan_schema,
    require_plan_items,
    resolve_download_options,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan-id", help="Plan ID; defaults to PLAN_ID in .env")
    parser.add_argument("--scenario-id", help="Scenario ID; defaults to SCENARIO_ID in .env")
    parser.add_argument("--format", choices=OUTPUT_FORMATS, default="csv")
    parser.add_argument("--plan-items", help="Comma-separated item IDs; required unless PLAN_ITEMS is set")
    parser.add_argument("--output", help="Output path; defaults to plan-data.<format>")
    add_download_arguments(parser)
    args = parser.parse_args()

    model_api, data_api = create_apis()
    plan_id = args.plan_id or os.getenv("PLAN_ID")
    if not plan_id:
        parser.error("Set --plan-id or PLAN_ID in .env")
    scenario_id = args.scenario_id or os.getenv("SCENARIO_ID")
    if not scenario_id:
        parser.error("Set --scenario-id or SCENARIO_ID in .env")
    schema = get_plan_schema(model_api, plan_id)
    plan_items = require_plan_items(schema, args.plan_items)

    extension, accept = OUTPUT_FORMATS[args.format]
    output = args.output or f"plan-data.{extension}"
    path = download_to_file(
        data_api,
        plan_id,
        scenario_id,
        plan_items,
        output,
        accept,
        **resolve_download_options(args),
    )
    print(f"Saved {args.format} data to {path}")


if __name__ == "__main__":
    main()
