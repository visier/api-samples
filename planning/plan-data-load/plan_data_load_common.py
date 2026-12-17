"""Shared setup and API helpers for the Planning Data Load samples."""

import csv
import os
from datetime import date
from pathlib import Path

from dotenv import load_dotenv
from visier_platform_sdk import ApiClient, Configuration, DataModelApi, PlanDataLoadApi

UPLOAD_METHODS = ("STRICT_UPLOAD", "SKIP_ERRORS")
CALCULATION_METHODS = ("NONE", "ROLLUP", "DISTRIBUTE")
OUTPUT_FORMATS = {
    "csv": ("csv", "text/csv, application/json"),
    "jsonlines": ("jsonl", "application/jsonlines, application/json"),
}
EDITABLE_SUBPLAN_STATUSES = {"IN_PROGRESS", "SENT_BACK"}


def read_csv(path):
    """Read CSV headers and rows without changing their values."""
    with Path(path).open("r", newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        return reader.fieldnames or [], list(reader)


def create_apis():
    """Load the shared environment file and create API clients from the SDK config."""
    load_dotenv(Path(__file__).resolve().parent / ".env")
    client = ApiClient(Configuration.from_env())
    return DataModelApi(client), PlanDataLoadApi(client)


def add_download_arguments(parser):
    """Add download filters shared by the Download Plan Data samples."""
    parser.add_argument("--period-start", help="Inclusive start date; defaults to PERIOD_START")
    parser.add_argument("--period-end", help="Inclusive end date; defaults to PERIOD_END")
    parser.add_argument("--currency", help="ISO 4217 currency; defaults to CURRENCY")
    parser.add_argument("--target-tenant-id", help="Target tenant; defaults to TARGET_TENANT_ID")


def resolve_download_options(args):
    """Use CLI download settings first, then the shared .env values."""
    period_start = args.period_start or os.getenv("PERIOD_START") or None
    period_end = args.period_end or os.getenv("PERIOD_END") or None
    if period_start:
        try:
            period_start = date.fromisoformat(period_start)
        except ValueError as error:
            raise ValueError("PERIOD_START and --period-start must use YYYY-MM-DD") from error
    if period_end:
        try:
            period_end = date.fromisoformat(period_end)
        except ValueError as error:
            raise ValueError("PERIOD_END and --period-end must use YYYY-MM-DD") from error

    options = {
        "period_start": period_start,
        "period_end": period_end,
        "currency": args.currency or os.getenv("CURRENCY") or None,
        # Setting this field to true is intended to prevent CSV file values from being evaluated as
        # formulas in apps such as Excel or Google Sheets, protecting against formula injection. In 
        # this script, which downloads and reuploads CSV files without going through such apps, this 
        # type of formula injection will not occur, so this field has been set to false. However, 
        # please review the use of this flag within your workflow.
        "sanitize_formulas": False,
        "target_tenant_id": args.target_tenant_id or os.getenv("TARGET_TENANT_ID") or None,
    }
    return {key: value for key, value in options.items() if value is not None}


def get_plan_schema(model_api, plan_id):
    details = model_api.plan_info_with_schema(plan_id, with_schema=True)
    if details.var_schema is None:
        raise RuntimeError(f"Plan details for {plan_id} returned no schema")
    return details.var_schema


def require_plan_items(schema, explicit=None, all_items=False):
    requested = explicit or os.getenv("PLAN_ITEMS")
    if all_items:
        items = [item.id for item in schema.plan_items or [] if item.id]
    elif requested:
        items = [item.strip() for item in requested.split(",") if item.strip()]
    else:
        raise SystemExit("Specify plan items with --plan-items or PLAN_ITEMS in .env")

    available_items = {item.id for item in schema.plan_items or [] if item.id}
    if not items:
        raise SystemExit("Plan schema returned no plan items")
    missing = [item for item in items if item not in available_items]
    if missing:
        raise SystemExit("Plan schema does not contain the requested item(s): " + ", ".join(missing))
    return items


def list_main_plan_and_subplans(model_api, main_plan_id):
    """List a main plan and its subplans, preserving the main plan as the first result."""
    plans = []
    page = 1
    while True:
        response = model_api.plan_data_loadl_list(
            exclude_subplans=False,
            max_results="50",
            page=str(page),
            main_plan_id=main_plan_id,
        )
        page_plans = response.plans or []
        plans.extend(page_plans)
        if len(page_plans) < 50:
            break
        page += 1

    main_plan = None
    for plan in plans:
        if plan.uuid == main_plan_id:
            main_plan = plan
            break
    if main_plan is None:
        raise SystemExit(f"Main plan {main_plan_id} was not returned by the plan list API")
    return [main_plan, *(plan for plan in plans if plan.uuid != main_plan_id)]


def find_scenario(plan, scenario_id):
    for scenario in plan.scenarios or []:
        if scenario.uuid == scenario_id:
            return scenario.uuid
    raise ValueError(f"Scenario {scenario_id} is unavailable on plan {plan.uuid}")


def upload_policy(plan):
    """Return whether the plan is editable and why, based on its plan status."""
    if not plan.parent_plan_uuid:
        if any((collaboration.status or "").lower() == "open" for collaboration in plan.collaborations or []):
            return False, "main plan has an open collaboration"
        return True, "main plan has no open collaboration"

    status = (plan.plan_status or "").upper()
    if status in EDITABLE_SUBPLAN_STATUSES:
        return True, f"subplan status is {status}"
    reasons = {
        "SUBMITTED": "submitted subplans are locked for editing",
        "CONSOLIDATED": "subplans are closed; reopen them before editing",
        "AWAITS_USER_ACTION": "subplan is blocked pending owner action",
        "ASSIGNED": "subplan has not been opened",
    }
    return False, reasons.get(status, f"unrecognized or non-editable subplan status {status or '(missing)'}")


def download_to_file(api, plan_id, scenario_id, plan_items, destination, accept, **options):
    """Stream a plan data download to disk."""
    response = api.plan_data_download_without_preload_content(
        plan_id,
        scenario_id,
        plan_item=plan_items,
        **options,
        _headers={"Accept": accept},
    )
    if response.status != 200:
        raise RuntimeError(f"Download failed: HTTP {response.status}: {response.data!r}")

    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as output:
        for chunk in response.stream(amt=64 * 1024, decode_content=True):
            if chunk:
                output.write(chunk)
    return path


def resolve_upload_settings(method=None, calculation=None):
    method = str(method if method is not None else os.getenv("METHOD", "SKIP_ERRORS")).upper()
    calculation = str(calculation if calculation is not None else os.getenv("CALCULATION", "NONE")).upper()
    if method not in UPLOAD_METHODS:
        raise ValueError("METHOD must be one of " + ", ".join(UPLOAD_METHODS))
    if calculation not in CALCULATION_METHODS:
        raise ValueError("CALCULATION must be one of " + ", ".join(CALCULATION_METHODS))
    return method, calculation


def validate_and_upload(
    api,
    plan_id,
    scenario_id,
    csv_path,
    apply=False,
    method=None,
    calculation=None,
    currency=None,
    target_tenant_id=None,
):
    """Validate first, and upload only when requested and validation permits it."""
    method, calculation = resolve_upload_settings(method, calculation)
    data = Path(csv_path).read_bytes()
    options = {"file": data, "calculation": calculation}
    if currency:
        options["currency"] = currency
    if target_tenant_id:
        options["target_tenant_id"] = target_tenant_id

    validation = api.plan_data_upload(plan_id, scenario_id, method="VALIDATE", **options)
    if validation.errors and method == "STRICT_UPLOAD":
        return False, validation
    if not apply:
        return True, validation
    return True, api.plan_data_upload(plan_id, scenario_id, method=method, **options)


def response_summary(response):
    return (
        f"updated_cells_count={response.updated_cells_count}, "
        f"potential_updated_cells_count={response.potential_updated_cells_count}, "
        f"errors={len(response.errors or [])}"
    )


def print_plan_data_load_errors(stage, errors):
    """Print API row errors as readable row, code, and message details."""
    if not errors:
        return

    print(f"{stage}: {len(errors)} error(s)")
    for error in errors:
        row = f"Row {error.row}" if error.row is not None else "Row unknown"
        rci = f" [{error.rci}]" if error.rci else ""
        message = error.error_message or "No error details provided"
        print(f"  {row}:{rci} {message}")
