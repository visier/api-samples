"""Download plan data for a main plan and all of its subplans."""

import argparse
import re

from data_out_common import (
    create_apis,
    add_download_arguments,
    download_to_file,
    get_plan_schema,
    get_attr,
    require_plan_items,
    require_env,
    resolve_download_options,
)


def list_plan_tree(model_api, main_plan_id):
    """Fetch all accessible plans and follow parentPlanUuid from the root."""
    page = 1
    plans = []
    while True:
        response = model_api.plan_data_loadl_list(
            exclude_subplans=False,
            max_results="50",
            page=str(page),
            main_plan_id=main_plan_id,
        )
        batch = get_attr(response, "plans", []) or []
        plans.extend(batch)
        if len(batch) < 50:
            break
        page += 1

    by_id = {str(get_attr(p, "uuid")): p for p in plans}
    root = by_id.get(str(main_plan_id))
    if root is None:
        raise SystemExit(f"Main plan {main_plan_id} was not returned by the plan list API")

    # Build the tree from the documented parentPlanUuid field. This keeps the
    # traversal correct for nested subplans and avoids relying on list order.
    children = {}
    for plan in plans:
        parent_id = get_attr(plan, "parent_plan_uuid") or get_attr(plan, "parentPlanUuid")
        if parent_id:
            children.setdefault(str(parent_id), []).append(plan)

    ordered, pending, visited = [], [root], set()
    while pending:
        plan = pending.pop(0)
        plan_id = str(get_attr(plan, "uuid"))
        if plan_id in visited:
            continue
        visited.add(plan_id)
        ordered.append(plan)
        pending.extend(children.get(plan_id, []))
    return ordered


def scenario_id_for(plan, requested_scenario_name):
    scenarios = get_attr(plan, "scenarios", []) or []
    if requested_scenario_name:
        match = next((s for s in scenarios if str(get_attr(s, "display_name") or get_attr(s, "displayName")) == requested_scenario_name), None)
        if not match:
            raise SystemExit(f"Scenario named {requested_scenario_name!r} is unavailable on plan {get_attr(plan, 'uuid')}")
    else:
        if not scenarios:
            raise SystemExit(f"Plan {get_attr(plan, 'uuid')} has no accessible scenarios")
        match = scenarios[0]
    return str(get_attr(match, "uuid") or get_attr(match, "id"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--format", choices=("csv", "jsonlines"), default="csv")
    parser.add_argument("--plan-items", help="Comma-separated item IDs; defaults to PLAN_ITEMS")
    parser.add_argument("--scenario-name", help="Scenario display name to select on every plan; defaults to each plan's first scenario")
    parser.add_argument("--output-dir", default="plan-tree-export")
    add_download_arguments(parser)
    args = parser.parse_args()
    download_options = resolve_download_options(args)

    model_api, data_api = create_apis()
    root_id = require_env("PLAN_ID")
    ext = "jsonl" if args.format == "jsonlines" else "csv"
    accept = "application/jsonlines, application/json" if ext == "jsonl" else "text/csv, application/json"
    failures = []
    for plan in list_plan_tree(model_api, root_id):
        plan_id = str(get_attr(plan, "uuid"))
        try:
            schema = get_plan_schema(model_api, plan_id)
            plan_items = require_plan_items(schema, args.plan_items)
            scenario_id = scenario_id_for(plan, args.scenario_name)
            name = re.sub(r"[^A-Za-z0-9._-]+", "_", str(get_attr(plan, "display_name", plan_id))).strip("_")
            destination = f"{args.output_dir}/{name}-{plan_id}.{ext}"
            download_to_file(data_api, plan_id, scenario_id, plan_items, destination, accept, **download_options)
            print(f"Downloaded {get_attr(plan, 'display_name', plan_id)} ({plan_id}) -> {destination}")
        except Exception as error:
            failures.append((plan_id, str(error)))
            print(f"Download failed for {get_attr(plan, 'display_name', plan_id)} ({plan_id}): {error}")

    if failures:
        print("Tree download completed with failures:")
        for plan_id, message in failures:
            print(f"- {plan_id}: {message}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
