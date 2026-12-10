"""Download one plan scenario as CSV or JSON Lines."""

import argparse

from data_out_common import (
    create_apis,
    add_download_arguments,
    download_to_file,
    get_plan_schema,
    require_env,
    require_plan_items,
    resolve_download_options,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--format", choices=("csv", "jsonlines"), default="csv")
    parser.add_argument("--plan-items", help="Comma-separated item IDs; defaults to PLAN_ITEMS")
    parser.add_argument("--output", help="Output path; defaults to plan-data.<format>")
    add_download_arguments(parser)
    args = parser.parse_args()

    model_api, data_api = create_apis()
    plan_id = require_env("PLAN_ID")
    scenario_id = require_env("SCENARIO_ID")
    schema = get_plan_schema(model_api, plan_id)
    plan_items = require_plan_items(schema, args.plan_items)

    output = args.output or f"plan-data.{ 'jsonl' if args.format == 'jsonlines' else 'csv' }"
    accept = "application/jsonlines, application/json" if args.format == "jsonlines" else "text/csv, application/json"
    path = download_to_file(data_api, plan_id, scenario_id, plan_items, output, accept, **resolve_download_options(args))
    print(f"Saved {args.format} data to {path}")


if __name__ == "__main__":
    main()
