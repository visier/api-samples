"""Download a main plan tree, validate each writable plan, and optionally upload."""

import argparse
import csv
import os
import re
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "data-out"))

from data_out_common import (
    add_download_arguments,
    CALCULATION_METHODS,
    UPLOAD_METHODS,
    create_apis,
    download_to_file,
    get_plan_schema,
    get_attr,
    require_env,
    require_plan_items,
    response_summary,
    resolve_download_options,
    validate_and_upload,
)
from download_plan_tree import list_plan_tree


EDITABLE_SUBPLAN_STATUSES = {"IN_PROGRESS", "SENT_BACK"}


def scenario_for(plan, requested_name, is_main):
    scenarios = get_attr(plan, "scenarios", []) or []
    collaborations = get_attr(plan, "collaborations", []) or []
    open_collaborations = [c for c in collaborations if str(get_attr(c, "status", "")).lower() == "open"]

    if requested_name:
        selected = next(
            (s for s in scenarios if str(get_attr(s, "display_name", "")) == requested_name),
            None,
        )
        if selected is None:
            raise ValueError(f"Scenario {requested_name!r} is unavailable on plan {get_attr(plan, 'uuid')}")
    elif open_collaborations:
        collaboration_scenario_id = get_attr(open_collaborations[0], "scenario_id")
        selected = next(
            (s for s in scenarios if str(get_attr(s, "uuid")) == str(collaboration_scenario_id)),
            None,
        )
        if selected is None:
            raise ValueError(
                f"The open collaboration scenario {collaboration_scenario_id} is not listed on plan {get_attr(plan, 'uuid')}"
            )
    elif scenarios:
        selected = scenarios[0]
    else:
        raise ValueError(f"Plan {get_attr(plan, 'uuid')} has no accessible scenarios")

    # When an active collaboration defines the writable scenario, don't allow
    # the caller to accidentally target another scenario by name.
    if not is_main and open_collaborations:
        collaboration_scenario_id = str(get_attr(open_collaborations[0], "scenario_id"))
        selected_id = str(get_attr(selected, "uuid"))
        if selected_id != collaboration_scenario_id:
            raise ValueError(
                f"Plan {get_attr(plan, 'uuid')} is in collaboration; select its collaboration scenario"
            )
    return str(get_attr(selected, "uuid"))


def upload_policy(plan, is_main):
    if is_main:
        open_collaboration = any(
            str(get_attr(item, "status", "")).lower() == "open"
            for item in (get_attr(plan, "collaborations", []) or [])
        )
        if open_collaboration:
            return False, "main plan has an open collaboration"
        return True, "main plan has no open collaboration"

    status = str(get_attr(plan, "plan_status", "")).upper()
    if status in EDITABLE_SUBPLAN_STATUSES:
        return True, f"subplan status is {status}"
    if status == "SUBMITTED":
        return False, "submitted subplans are locked for editing"
    if status == "CONSOLIDATED":
        return False, "consolidated subplans are closed; reopen them before editing"
    if status == "AWAITS_USER_ACTION":
        return False, "subplan is blocked pending owner action"
    if status == "ASSIGNED":
        return False, "subplan has not been opened"
    return False, f"unrecognized or non-editable subplan status {status or '(missing)'}"


def increment_first_numeric_cell(csv_path, item_id, increment):
    """Increment the first numeric value in one plan-item column."""
    with open(csv_path, "r", newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        fieldnames = reader.fieldnames or []
        column = next((name for name in fieldnames if name.lstrip("'") == item_id), None)
        if column is None:
            raise ValueError(f"CSV has no column for plan item {item_id}")
        rows = list(reader)

    for index, row in enumerate(rows):
        raw_value = (row.get(column) or "").strip()
        if not raw_value:
            continue
        try:
            updated = Decimal(raw_value) + increment
        except InvalidOperation:
            continue
        row[column] = format(updated, "f")
        with open(csv_path, "w", newline="", encoding="utf-8") as target:
            writer = csv.DictWriter(target, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
        return index + 1
    raise ValueError(f"CSV has no numeric values for plan item {item_id}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario-name", help="Optional scenario display name to use where available")
    parser.add_argument("--output-dir", default="plan-tree-round-trip")
    parser.add_argument("--plan-items", help="Comma-separated item IDs; defaults to PLAN_ITEMS")
    add_download_arguments(parser)
    parser.add_argument(
        "--method",
        choices=UPLOAD_METHODS,
        help="Upload method; defaults to METHOD in the shared .env file",
    )
    parser.add_argument(
        "--calculation",
        choices=CALCULATION_METHODS,
        help="Calculation mode; defaults to CALCULATION in the shared .env file",
    )
    parser.add_argument("--increment-item", help="Optionally increment the first numeric cell for this plan item on each writable plan")
    parser.add_argument("--increment-by", help="Decimal increment used with --increment-item")
    parser.add_argument("--apply", action="store_true", help="Upload after every writable plan validates")
    args = parser.parse_args()
    if bool(args.increment_item) != bool(args.increment_by):
        parser.error("--increment-item and --increment-by must be provided together")
    try:
        increment = Decimal(args.increment_by) if args.increment_by else None
    except InvalidOperation:
        parser.error("--increment-by must be a decimal number")

    model_api, data_api = create_apis()
    download_options = resolve_download_options(args)
    main_plan_id = require_env("PLAN_ID")
    records = []
    failures = []
    for plan in list_plan_tree(model_api, main_plan_id):
        plan_id = str(get_attr(plan, "uuid"))
        is_main = not bool(get_attr(plan, "parent_plan_uuid"))
        can_upload, reason = upload_policy(plan, is_main)
        try:
            scenario_id = scenario_for(plan, args.scenario_name, is_main)
        except ValueError as error:
            print(f"Skipping plan {plan_id}: {error}")
            continue

        name = re.sub(r"[^A-Za-z0-9._-]+", "_", str(get_attr(plan, "display_name", plan_id))).strip("_")
        destination = f"{args.output_dir}/{name}-{plan_id}.csv"
        try:
            schema = get_plan_schema(model_api, plan_id)
            plan_items = require_plan_items(schema, args.plan_items)
            path = download_to_file(
                data_api,
                plan_id,
                scenario_id,
                plan_items,
                destination,
                "text/csv, application/json",
                **download_options,
            )
        except Exception as error:
            failures.append((plan_id, "download", str(error)))
            print(f"Download failed for {get_attr(plan, 'display_name', plan_id)} ({plan_id}): {error}")
            continue
        if can_upload and args.increment_item:
            try:
                row_number = increment_first_numeric_cell(path, args.increment_item, increment)
            except Exception as error:
                failures.append((plan_id, "edit", str(error)))
                print(f"Edit failed for {plan_id}: {error}")
                continue
            print(f"Incremented {args.increment_item} by {args.increment_by} in first numeric row {row_number} for {plan_id}")
        records.append((plan, plan_id, scenario_id, path, can_upload, reason))
        mode = "download + validate/upload" if can_upload else f"download only ({reason})"
        print(f"Downloaded {get_attr(plan, 'display_name', plan_id)} [{get_attr(plan, 'plan_status', 'main')}] -> {path}; {mode}")

    validated_records = []
    for plan, plan_id, scenario_id, path, can_upload, reason in records:
        if not can_upload:
            continue
        try:
            valid, response = validate_and_upload(
                data_api,
                plan_id,
                scenario_id,
                path,
                apply=False,
                method=args.method,
                calculation=args.calculation,
                currency=download_options.get("currency"),
                target_tenant_id=download_options.get("target_tenant_id"),
            )
        except Exception as error:
            failures.append((plan_id, "validation", str(error)))
            print(f"Validation failed for {plan_id}: {error}")
            continue
        print(f"Validated {path} for {plan_id}: {response_summary(response)}")
        if valid:
            validated_records.append((plan, plan_id, scenario_id, path, can_upload, reason))
        else:
            failures.append((plan_id, "validation", str(response)))

    if args.apply:
        for plan, plan_id, scenario_id, path, _can_upload, _reason in validated_records:
            try:
                valid, response = validate_and_upload(
                    data_api,
                    plan_id,
                    scenario_id,
                    path,
                    apply=True,
                    method=args.method,
                    calculation=args.calculation,
                    currency=download_options.get("currency"),
                    target_tenant_id=download_options.get("target_tenant_id"),
                )
                if not valid:
                    failures.append((plan_id, "upload", str(response)))
                    print(f"Upload skipped for {plan_id}; pre-upload validation failed: {response}")
                    continue
                print(f"Uploaded {path} to plan {plan_id}, scenario {scenario_id}: {response_summary(response)}")
            except Exception as error:
                failures.append((plan_id, "upload", str(error)))
                print(f"Upload failed for {plan_id}: {error}")
    elif records:
        print("Downloads and validations are complete. Pass --apply to upload validated CSVs to writable plans.")

    if failures:
        print("Plan tree run completed with failures:")
        for plan_id, stage, message in failures:
            print(f"- {plan_id} ({stage}): {message}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
