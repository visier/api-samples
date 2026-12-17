import argparse
import json
import os
from pathlib import Path
from typing import Dict, List, Tuple

import pandas as pd
from dotenv import load_dotenv
from pandas import DataFrame

from visier_platform_sdk import (
    ApiClient,
    Configuration,
    DataModelApi,
    PlanDataLoadApi,
    PlanSchemaDTO,
    PlanSegmentLevelMemberDTO,
)

from ..plan_data_load_common import print_plan_data_load_errors
from .plan_schema import PlanSegmentMemberWithLevelId

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

PLAN_ID = os.getenv('PLAN_ID')
SCENARIO_ID = os.getenv('SCENARIO_ID')

METHOD = os.getenv('METHOD', 'SKIP_ERRORS')
CALCULATION = os.getenv('CALCULATION', 'NONE')

SAMPLE_DIRECTORY = Path(__file__).resolve().parent


def sample_path(name):
    path = Path(name)
    return path if path.is_absolute() else SAMPLE_DIRECTORY / path


SOURCE_FILENAME = sample_path(os.getenv('SOURCE_FILENAME', 'source.csv'))
MAPPED_DATA_LOAD_FILENAME = sample_path(os.getenv('MAPPED_DATA_LOAD_FILENAME', 'mapped-data-load.csv'))
MAPPED_ADD_REMOVE_FILENAME = sample_path(os.getenv('MAPPED_ADD_REMOVE_FILENAME', 'mapped-add-remove.csv'))

MISSING_ROW_RCIS = {'RCIP980022', 'RCIP980021', 'RCIP972046'}

config = Configuration.from_env()
api_client = ApiClient(config)
plan_data_load_api = PlanDataLoadApi(api_client)
data_load_api = DataModelApi(api_client)


def load_data_into_visier(
    filename, method, counter, plan_id, scenario_id, calculation=CALCULATION
) -> Tuple[List[int], List]:
    """
    Load a mapped CSV and return missing row numbers and all API row errors.
    """
    print(f"Loading file: {filename} into Visier using calculation={calculation} and method={method}...")
    with open(filename, 'rb') as source:
        data = source.read()
    dto = plan_data_load_api.plan_data_upload(
        plan_id,
        scenario_id,
        calculation=calculation,
        method=method,
        file=data
    )
    load_errors = dto.errors or []
    missing_row_indices = []
    seen_missing_messages = set()
    for error in load_errors:
        # Several cells can report the same missing row; add that row only once.
        if error.rci in MISSING_ROW_RCIS and error.error_message not in seen_missing_messages:
            seen_missing_messages.add(error.error_message)
            missing_row_indices.append(error.row)

    if not load_errors:
        if method != "VALIDATE":
            print(f"No errors during data load! Updated {dto.updated_cells_count} cells")

    print(f"Updated cell count: {dto.updated_cells_count}")
    with open(f"DataLoadLog_{counter}_{plan_id}_{scenario_id}_{method}.json", "w") as file:
        json.dump(dto.to_dict(), file, separators=(',', ':'))
    return missing_row_indices, load_errors


def send_added_rows_to_visier(
    filename, plan_id, method=METHOD
) -> Tuple[List[PlanSegmentLevelMemberDTO], List]:
    """
    Uses the Planning Data Load API to add rows to the specified plan.
    """
    print("Adding rows to plan...")
    with open(filename, 'rb') as source:
        data = source.read()
    response = plan_data_load_api.plan_row_data_load(
        plan_id,
        method=method,
        file=data
    )
    print(f"Added & removed rows. Added rows: {response.added_rows_count} Removed rows: {response.removed_rows_count}")
    return response.custom_members or [], response.errors or []


def add_missing_rows_to_plan(
    row_indices_to_add: List[int],
    schema: PlanSchemaDTO,
    file_name: str,
    plan_id,
    method=METHOD,
) -> Tuple[List[PlanSegmentLevelMemberDTO], List]:
    """
    Generates a CSV and then uses the Planning Data Load API to add or remove rows.
    Assumes that a mapped file for data loading has already been created.

    :param row_indices_to_add: The row indices in the existing mapped file to add to the plan.
    :param schema: The schema of the plan.
    :param file_name: The name of the CSV file to generate.
    :param plan_id: The ID of the plan to update.
    :returns: Custom members accepted by the API and any row-level errors.
    """
    print("Generating the csv for adding missing rows to plan...")
    data_to_upload = pd.read_csv(MAPPED_DATA_LOAD_FILENAME).to_dict('index')
    new_row_data = []
    for idx in row_indices_to_add:
        data_upload_row_data = data_to_upload[idx]
        row_data = {}
        for segment_level in schema.plan_segment_level_members:
            row_data.update(
                {
                    segment_level.segment_level_id: data_upload_row_data[segment_level.segment_level_id]
                }
            )
        # Adds the value for the Add/Remove column.
        row_data.update({"Add/Remove": "Add"})
        new_row_data.append(row_data)

    write_to_csv(new_row_data, file_name)
    return send_added_rows_to_visier(file_name, plan_id, method)


def get_source_data() -> DataFrame:
    """
    Gets data from the source.
    Modify this function to get it to call your database API.
    For now, we are sourcing from a local CSV file.
    :returns: A data frame of the source file
    """
    print(f"Reading file from {SOURCE_FILENAME}...")
    raw_data = pd.read_csv(SOURCE_FILENAME)
    return raw_data


def map_data(source_data: DataFrame, schema: PlanSchemaDTO):
    """
    Maps the source data into a CSV based on the schema of the plan.

    :param source_data: Data from third-party application.
    :param schema: The schema of the plan.
    """
    print("Mapping source data based on plan schema...")
    data = source_data.to_dict('index')
    flattened_member_list = [
        PlanSegmentMemberWithLevelId(
            id=member.id,
            display_name=member.display_name,
            segment_id=segment_members.segment_level_id,
            is_custom=member.is_custom,
            parent_id=member.parent_id,
        )
        for segment_members in schema.plan_segment_level_members
        for member in segment_members.members
    ]
    return [
        upload_row
        for row_data in data.values()
        for upload_row in map_row_data(row_data, schema, flattened_member_list)
    ]


def map_row_data(
    row_data,
    schema: PlanSchemaDTO,
    member_list: List[PlanSegmentMemberWithLevelId],
) -> List[Dict[str, str]]:
    """
    Transforms source data to match the plan schema. Update this function for a different source format.
    """

    # Hardcoded headers from the source data.
    source_org_key = "Organization Hierarchy"
    source_loc_key = "Location"
    non_time_period_keys = [source_org_key, source_loc_key]

    # Gets the member for the two dimensions provided in the source data.
    source_org_member = row_data[source_org_key]
    source_loc_member = row_data[source_loc_key]
    leaf_members = [source_org_member, source_loc_member]

    # Convert the source's time-period columns to the date format accepted by the API.
    time_period_keys_from_source = [key for key in row_data if key not in non_time_period_keys]
    time_period_lookup = generate_time_lookup(time_period_keys_from_source)

    segment_level_keys = list(map(lambda l: l.segment_level_id, schema.plan_segment_level_members))

    all_paths = {}
    for leaf_member in leaf_members:
        member_info = None
        for member in member_list:
            if member.display_name == leaf_member:
                member_info = member
                break
        if member_info is None:
            print("Could not find member: " + leaf_member)
            # Assume it's the top level of location.
            all_paths.update(
                {
                    'Location.Location_1': leaf_member
                }
            )
        else:
            path = parent_path(member_info, member_list)
            all_paths.update(path)

    formatted_visier_data = []
    for time_period in time_period_keys_from_source:
        data_for_visier = {
            'periodId': time_period_lookup[time_period],
            'Headcount_And_Cost_Planning.Headcount': row_data[time_period]
        }

        for segment_level_id in segment_level_keys:
            if segment_level_id in all_paths:
                data_for_visier[segment_level_id] = all_paths[segment_level_id]
            else:
                data_for_visier[segment_level_id] = ""

        formatted_visier_data.append(data_for_visier)
    return formatted_visier_data


def generate_time_lookup(source_time_keys: List[str]) -> Dict[str, str]:
    """
    Creates a map from the source's time keys to the plan schema keys by transforming the source's time keys
    to match the keys used by the plan schema. The source data format is MM/YY
    while the plan schema format is YYYY-MM-DD.

    Modify this function if your source's time format is different from the sample file.
    You might need to do a different kind of mapping in this function.
    For example, if your source data can map to the display name of the time period instead of the date,
    you can pass the schema in this function and match it by the time period display name.
    """
    time_key_dict = {}
    for key in source_time_keys:
        month_and_year = key.split('/')
        month = month_and_year[0]
        if len(month) == 1:
            month = f"0{month}"
        schema_key = f"20{month_and_year[1]}-{month}-01"
        time_key_dict[key] = schema_key
    return time_key_dict


def write_to_csv(data: List[Dict], filename: str):
    data_frame = pd.DataFrame.from_records(data)
    data_frame.to_csv(filename, index=False)



def generate_data_upload_csv(filename: str, raw: DataFrame, plan_id):
    """
    Writes a CSV file for loading the data into Visier.

    :param filename: The name of the CSV file to generate.
    :param raw: The source data as a DataFrame.
    :param plan_id: The ID of the plan whose schema should be used.
    """
    print(f'Generating CSV for data load filename:{filename}')
    print(f"Fetching plan schema for plan with id: {plan_id}")
    schema = data_load_api.plan_info_with_schema(plan_id, with_schema=True).var_schema
    if schema is None:
        raise RuntimeError(f"Plan details for {plan_id} returned no schema")
    print("Successfully retrieved plan details and schema!")
    mapped_data = map_data(raw, schema)
    write_to_csv(mapped_data, filename)
    return schema


def update_data_load_file_with_custom_member_id(
    custom_members: List[PlanSegmentLevelMemberDTO], schema: PlanSchemaDTO
):
    """
    Updates the mapped file with IDs returned by the Add or remove plan rows endpoint.
    :param custom_members: The list of custom members in the plan.
    :param schema: The schema of the plan.
    """
    print('Updating data load file...')
    mapped_file = pd.read_csv(MAPPED_DATA_LOAD_FILENAME)
    data = mapped_file.to_dict("index")
    segment_headers: List[str] = [
        segment_level.segment_level_id for segment_level in schema.plan_segment_level_members
    ]
    updated_data = []
    for index in data.keys():
        row = data[index]
        for header in segment_headers:
            curr_row_member = row[header]
            maybe_custom_member = None
            for member in custom_members:
                if member.display_name == curr_row_member:
                    maybe_custom_member = member
                    break
            if maybe_custom_member is not None:
                row[header] = maybe_custom_member.id
        updated_data.append(row)
    write_to_csv(updated_data, MAPPED_DATA_LOAD_FILENAME)


def parent_path(
    member: PlanSegmentMemberWithLevelId,
    member_list: List[PlanSegmentMemberWithLevelId],
) -> Dict[str, str]:
    """Return this member and its known ancestors as segment-level to member IDs."""
    path = {member.segment_id: member.id}
    if not member.parent_id:
        return path

    parent_member = None
    for candidate in member_list:
        if candidate.id == member.parent_id:
            parent_member = candidate
            break
    if parent_member is not None:
        path.update(parent_path(parent_member, member_list))
    return path


def main():
    parser = argparse.ArgumentParser(description="Map and upload plan data using the Planning Data Load API.")
    parser.add_argument("--plan-id", help="Plan ID; defaults to PLAN_ID in .env")
    parser.add_argument("--scenario-id", help="Scenario ID; defaults to SCENARIO_ID in .env")
    parser.add_argument(
        "--method",
        choices=("VALIDATE", "STRICT_UPLOAD", "SKIP_ERRORS"),
        help="Upload method; defaults to METHOD in .env",
    )
    parser.add_argument(
        "--calculation",
        choices=("NONE", "ROLLUP", "DISTRIBUTE"),
        help="Calculation mode; defaults to CALCULATION in .env",
    )
    args = parser.parse_args()
    plan_id = args.plan_id or PLAN_ID
    scenario_id = args.scenario_id or SCENARIO_ID
    method = (args.method if args.method is not None else METHOD).upper()
    calculation = (args.calculation if args.calculation is not None else CALCULATION).upper()
    if method not in ("VALIDATE", "STRICT_UPLOAD", "SKIP_ERRORS"):
        parser.error("METHOD must be VALIDATE, STRICT_UPLOAD, or SKIP_ERRORS")
    if calculation not in ("NONE", "ROLLUP", "DISTRIBUTE"):
        parser.error("CALCULATION must be NONE, ROLLUP, or DISTRIBUTE")
    if not plan_id:
        parser.error("Set --plan-id or PLAN_ID in .env")
    if not scenario_id:
        parser.error("Set --scenario-id or SCENARIO_ID in .env")

    source_data = get_source_data()
    schema = generate_data_upload_csv(MAPPED_DATA_LOAD_FILENAME, source_data, plan_id)
    missing_row_indices, _ = load_data_into_visier(
        MAPPED_DATA_LOAD_FILENAME, "VALIDATE", 1,
        plan_id, scenario_id, calculation,
    )
    row_add_errors = []

    # If rows are missing, add them to the plan before uploading their values.
    if missing_row_indices:
        custom_members_in_plan, row_add_errors = add_missing_rows_to_plan(
            missing_row_indices, schema, MAPPED_ADD_REMOVE_FILENAME, plan_id, method
        )
        if custom_members_in_plan:
            update_data_load_file_with_custom_member_id(custom_members_in_plan, schema)
        print_plan_data_load_errors("Row addition", row_add_errors)

    # Load the data after rows have been added to the plan and the CSV file has been updated with the IDs of
    # the newly added rows.
    _, upload_errors = load_data_into_visier(
        MAPPED_DATA_LOAD_FILENAME, method, 2,
        plan_id, scenario_id, calculation,
    )
    stage = "Final validation" if method == "VALIDATE" else "Data upload"
    print_plan_data_load_errors(stage, upload_errors)

    if row_add_errors or upload_errors:
        if method == "VALIDATE":
            print("Validation found row errors; no plan values were uploaded.")
        elif method == "SKIP_ERRORS":
            print("Upload Plan Data may be partially complete; valid rows may have been processed.")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
