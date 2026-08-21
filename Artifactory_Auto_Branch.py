##############################################################################
# @file
#
# Discover modules directly from Artifactory under a source organization path,
# then copy each module revision to a destination organization and rewrite the
# destination ivy xml organization references using JFrog REST API. Allowing for easy migration of modules from one organization to another.
# 
# Dependencies do not need to exist in the destination organization, they will be copied as well.
# See readme for command examples. 
#
# @Author: Zachery Fornero
# 
# @par Copyright (c) 2026 Rockwell Automation Technologies, Inc.
#     All rights reserved.
##############################################################################
import argparse
from collections import defaultdict
import json
import logging
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

import mod_copy
import rest

LOG = logging.getLogger(__name__)


def get_arguments():
    """
    Function to fetch parameters from command line and return them as an object.
    """
    parser = argparse.ArgumentParser(
        """
        Auto-discover module revisions from a source organization and migrate
        them to a destination organization, including ivy xml org replacement.
        """.strip()
    )

    '''
    TESTING PARAMETERS:
    (Use when testing the script to avoid/limit changes to Artifactory)
    --limit x
    --dry_run
    --pause
    '''
    #Limits the amount of ivy/modules to edit mainly used for testing (0 means all) 
    parser.add_argument("--limit", default=0, type=int, dest="limit",
                        help="Maximum module revisions to process, 0 means all")
    
    #Used for testing doesn't modify any files just prints what it would do
    parser.add_argument("--dry_run", action="store_true", dest="dry_run",
                        help="Discover and print operations without changing Artifactory")
    
    #A small pause after each operation to allow for manual inspection of the changes being made mainly for testing purposes
    parser.add_argument("--pause", action="store_true", dest="pause",
                        help="Pause after each planned operation")
    
    '''
    AUTHENTICATION PARAMETERS
    (Required to allow for access into Artifactory)
    --art_server
    --crt
    --user_name
    --user_password
    '''
    #URL to Artifactory server this script will connect to it using the REST api 
    parser.add_argument("-s", "--art_server", required=True, dest="art_server",
                        help="Artifactory server URL, e.g. https://example.artifactory")
    
    #API certificate file path for the rest.Client to use for authentication (e.g. raca.pem)
    parser.add_argument("--crt", default="raca.pem", dest="crt",
                        help="Certificate file path used by existing rest.Client")
    
    #Username for Artifactory authentication(use whatever your artifactory username is)
    parser.add_argument("-n", "--user_name", required=True, dest="user_name",
                        help="Artifactory username")
    
    #your artifactory password for the username you provided above
    parser.add_argument("-p", "--user_password", required=True, dest="user_password",
                        help="Artifactory password")
    
    """
    REPO AND ORGANIZATION PARAMETERS
    (Required to specify where to discover modules from and where/if to copy them and how to rewrite the ivy xml files)
    --repo_path
    --source_org
    --source_orgs
    --destination_org
    --skip_existing
    --rewrite_only
    --module
    --revision
    """
    #The parent directory path to the repo where the modules are located, e.g. ivy_lvd_firmware_library/ivy 
    parser.add_argument("--repo_path", default="", dest="repo_path",
                        help="Repo path, e.g. ivy_lvd_firmware_library/ivy")
    
    #The source organization to discover modules from (e.g. com.ra.pcb.pftf if your org was from that organization)
    parser.add_argument("--source_org", default="", dest="source_org",
                        help="Source organization, e.g. com.ra.pcb.pftf")
    
    #Same thing as above but you can provide a comma separated list of source organizations to discover modules from.
    parser.add_argument("--source_orgs", default="", dest="source_orgs",
                        help="Comma-separated source organizations, e.g. com.ra.pcb.pftf,com.ra.pcb.pftf.r14")
    
    #New org to copy the modules to (e.g. com.ra.pcb.pftf.Zach if you want to copy the modules to that organization)
    parser.add_argument("--destination_org", default="", dest="destination_org",
                        help="Destination organization, e.g. com.ra.pcb.pftf.r14")

    #ignore existing modules in the destination org and only copy/edit new ones 
    parser.add_argument("--skip_existing", action="store_true", dest="skip_existing",
                        help="Skip module revisions that already exist in destination")
    
    #Only rewrite ivy xml files that already exist in destination org; do not copy
    parser.add_argument("--rewrite_only", action="store_true", dest="rewrite_only",
                        help="Only rewrite ivy xml files that already exist in destination org; do not copy")
    
    #Used to specify the module name to be processed (e.g. DataElement Must be used with --revision)
    parser.add_argument("--module", default="", dest="module",
                        help="Optional module name to process (e.g. DataElement)")

    #Used to specify Module revision to be copied(Must be used with --module)
    parser.add_argument("--revision", default="", dest="revision",
                        help="Optional revision to process with --module (e.g. 1.0.609)")

    #When used with --module and --revision, recursively follows ivy dependency tree and only copies/rewrites those modules
    parser.add_argument("--follow_deps", action="store_true", dest="follow_deps",
                        help="Recursively resolve and process only dependencies of --module/--revision")

    parser.add_argument("--branches_json", default="", dest="branches_json",
                        help="JSON file describing multiple migration entries to process in one run")

    return parser.parse_args()


def normalize_path(path):
    """
    Function to clean up the path string by removing leading/trailing whitespace and slashes.
    """
    return path.strip().strip("/")


def parse_source_orgs(single_source_org, csv_source_orgs):
    """
    Function to parse source organizations from single and list of orgs separated by commas NO DUPLICATES

    """
    orgs = []

    if single_source_org and single_source_org.strip():
        orgs.append(single_source_org.strip())

    if csv_source_orgs and csv_source_orgs.strip():
        for item in csv_source_orgs.split(','):
            value = item.strip()
            if value:
                orgs.append(value)

    unique_orgs = []
    seen = set()
    for org in orgs:
        if org not in seen:
            seen.add(org)
            unique_orgs.append(org)
    return unique_orgs


def _normalize_text(value):
    if value is None:
        return ""
    return str(value).strip()


def _get_field_from_dict(item, aliases):
    for alias in aliases:
        if alias in item:
            return _normalize_text(item.get(alias))
    return ""


def parse_requested_date(value):
    """Parse a JSON date in DD-MM-YY, DD-MM-YYYY, or ISO date format."""
    requested = _normalize_text(value)
    for date_format in ("%d-%m-%y", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(requested, date_format).date()
        except ValueError:
            continue
    raise ValueError(
        f"Invalid date '{requested}'. Use DD-MM-YY, DD-MM-YYYY, or YYYY-MM-DD."
    )


def revision_timestamp(client, ivy_path):
    """Return an ivy file's timestamp from Artifactory metadata or HTTP headers."""
    metadata_response = client.request("GET", f"/api/storage{ivy_path}")
    if metadata_response.success:
        try:
            metadata = json.loads(metadata_response.text)
            last_modified = metadata.get("lastModified") or metadata.get("created")
            if last_modified:
                normalized = last_modified.replace("Z", "+00:00")
                timestamp = datetime.fromisoformat(normalized)
                return timestamp if timestamp.tzinfo else timestamp.replace(tzinfo=timezone.utc)
        except (ValueError, TypeError, json.JSONDecodeError):
            LOG.warning("Unable to parse storage timestamp for %s", ivy_path)

    response = client.request("HEAD", ivy_path)
    if not response.success:
        return None

    last_modified = response.getheader("Last-Modified")
    if last_modified:
        try:
            from email.utils import parsedate_to_datetime
            timestamp = parsedate_to_datetime(last_modified)
            return timestamp if timestamp.tzinfo else timestamp.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError, IndexError):
            LOG.warning("Unable to parse Last-Modified header for %s: %s", ivy_path, last_modified)
    return None


def select_revision_by_date(client, repo_path, source_org, module_name, requested_date):
    """Select the latest module revision whose ivy file was modified on a date."""
    target_date = parse_requested_date(requested_date)
    module_root = f"{normalize_path(repo_path)}/{source_org}/{module_name}"
    matches = []

    for revision_entry in get_storage_children(client, module_root):
        if not revision_entry.get("folder", False):
            continue
        revision = child_name(revision_entry.get("uri", ""))
        if not revision:
            continue

        ivy_path = f"/{normalize_path(repo_path)}/{source_org}/{module_name}/{revision}/ivys/ivy-{revision}.xml"
        timestamp = revision_timestamp(client, ivy_path)
        if timestamp and timestamp.date() == target_date:
            matches.append((timestamp, revision))

    if not matches:
        return None
    return max(matches, key=lambda item: item[0])[1]


def load_branch_entries(json_path):
    """
    Load migration entries from JSON.

    Supported structures:
    - List of dicts
    - Dict with key 'branches' (or 'entries'/'items') containing list of dicts
    - List of lists in the order: [repo_path, source_org, destination_org, module, revision]
      Optionally with a header row as the first element.
    """
    if not os.path.isfile(json_path):
        raise ValueError(f"JSON config file not found: {json_path}")

    with open(json_path, "r", encoding="utf-8") as fh:
        payload = json.load(fh)

    items = payload
    if isinstance(payload, dict):
        for key in ("branches", "entries", "items"):
            if key in payload and isinstance(payload[key], list):
                items = payload[key]
                break

    if not isinstance(items, list):
        raise ValueError("JSON config must be a list or contain a list under branches/entries/items")

    if not items:
        return [], set()

    entries = []
    filtered_orgs = set()

    # Detect header row for list-of-lists format.
    header_index = None
    if isinstance(items[0], list) and len(items[0]) >= 5 and all(isinstance(x, str) for x in items[0]):
        lowered = [_normalize_text(x).lower() for x in items[0]]
        if any(x in lowered for x in ("destination", "destination_org", "pathtocopyto", "origin")):
            header_index = {
                "repo_path": None,
                "source_org": None,
                "destination_org": None,
                "module": None,
                "revision": None,
            }
            for idx, col in enumerate(lowered):
                if col in ("pathtocopyto", "repo_path", "path"):
                    header_index["repo_path"] = idx
                elif col in ("origin", "source", "source_org"):
                    header_index["source_org"] = idx
                elif col in ("destination", "dest", "destination_org"):
                    header_index["destination_org"] = idx
                elif col in ("module",):
                    header_index["module"] = idx
                elif col in ("revision", "rev"):
                    header_index["revision"] = idx

    for idx, item in enumerate(items):
        row_number = idx + 1

        if header_index is not None and idx == 0:
            continue

        if isinstance(item, dict):
            # filtered_orgs entry — not a branch, extract and skip.
            if "filtered_orgs" in item and len(item) == 1:
                val = item["filtered_orgs"]
                if isinstance(val, list):
                    filtered_orgs.update(v.strip() for v in val if v.strip())
                elif isinstance(val, str) and val.strip():
                    for v in val.split(","):
                        if v.strip():
                            filtered_orgs.add(v.strip())
                LOG.info("Loaded filtered_orgs: %s", filtered_orgs)
                continue
            entry = {
                "row": row_number,
                "repo_path": _get_field_from_dict(item, ["repo_path", "pathToCopyTo", "PathToCopyTo", "path"]),
                "source_org": _get_field_from_dict(item, ["origin", "source_org", "source", "Origin"]),
                "destination_org": _get_field_from_dict(item, ["destination", "destination_org", "dest", "Destination"]),
                "module": _get_field_from_dict(item, ["module", "Module"]),
                "revision": _get_field_from_dict(item, ["revision", "rev", "Revision"]),
                "date": _get_field_from_dict(item, ["date", "Date"]),
            }
        elif isinstance(item, list):
            if header_index is not None:
                def col(name):
                    col_idx = header_index[name]
                    if col_idx is None or col_idx >= len(item):
                        return ""
                    return _normalize_text(item[col_idx])

                entry = {
                    "row": row_number,
                    "repo_path": col("repo_path"),
                    "source_org": col("source_org"),
                    "destination_org": col("destination_org"),
                    "module": col("module"),
                    "revision": col("revision"),
                    "date": "",
                }
            else:
                if len(item) < 5:
                    LOG.warning("Skipping JSON row %s because it has fewer than 5 fields", row_number)
                    continue
                entry = {
                    "row": row_number,
                    "repo_path": _normalize_text(item[0]),
                    "source_org": _normalize_text(item[1]),
                    "destination_org": _normalize_text(item[2]),
                    "module": _normalize_text(item[3]),
                    "revision": _normalize_text(item[4]),
                    "date": "",
                }
        else:
            LOG.warning("Skipping JSON row %s because entry is not an object or list", row_number)
            continue

        if not entry["repo_path"] or not entry["source_org"] or not entry["destination_org"]:
            LOG.warning("Skipping JSON row %s due to missing required fields repo_path/source_org/destination_org", row_number)
            continue

        module_empty = entry["module"] == ""
        revision_empty = entry["revision"] == ""
        if entry["date"] and revision_empty:
            entry["_date_only"] = True
        # Only one of module/revision provided — defer to validation so user is prompted
        if module_empty != revision_empty and not entry["date"]:
            entry["_partial"] = True

        entries.append(entry)

    return entries, filtered_orgs


def duplicate_destination_entries(entries):
    grouped = defaultdict(list)
    for entry in entries:
        destination_key = entry["destination_org"].strip().lower()
        grouped[destination_key].append(entry)

    duplicates = {k: v for k, v in grouped.items() if len(v) > 1}
    return duplicates


def confirm_full_org_copy_entry(entry):
    print("")
    print("WARNING: This row will copy the ENTIRE source org.")
    print(
        f"Row {entry['row']} | repo_path={entry['repo_path']} | source_org={entry['source_org']} | "
        f"destination_org={entry['destination_org']}"
    )
    answer = input("Continue this full-org row? (Y/N): ").strip().lower()
    return answer in ("y", "yes")


def get_storage_children(client, repo_rel_path):
    """Return child entries from /api/storage for a repo-relative path."""
    # Query Artifactory storage API for immediate children under the provided path.
    # This is used as the primary discovery mechanism for module and revision folders.
    endpoint = f"/api/storage/{normalize_path(repo_rel_path)}"
    response = client.request("GET", endpoint)
    if not response.success:
        LOG.warning("Storage query failed for %s with status %s", endpoint, response.status)
        return []
    try:
        payload = json.loads(response.text)
    except ValueError:
        LOG.warning("Storage query returned non-json payload for %s", endpoint)
        return []
    return payload.get("children", [])


def storage_path_exists(client, repo_rel_path):
    """Return True if /api/storage path exists and is accessible."""
    endpoint = f"/api/storage/{normalize_path(repo_rel_path)}"
    response = client.request("GET", endpoint)
    return response.status == 200


def child_name(uri_value):
    """Return normalized child name by trimming leading and trailing slashes."""
    return uri_value.strip("/")


def ivy_exists(client, repo_path, org, module_name, revision):
    """
    Check whether a destination/source ivy xml file exists for a module revision.

    Uses HTTP HEAD to avoid downloading content when only existence is required.
    Checks both module-level and org-level paths.
    """
    # Check module-level path first
    module_ivy_path = f"/{normalize_path(repo_path)}/{org}/{module_name}/{revision}/ivys/ivy-{revision}.xml"
    response = client.request("HEAD", module_ivy_path)
    if response.status == 200:
        return True
    
    # Check org-level path as fallback
    org_ivy_path = f"/{normalize_path(repo_path)}/{org}/ivys/ivy-{revision}.xml"
    response = client.request("HEAD", org_ivy_path)
    return response.status == 200


def rewrite_org_level_ivy(client, repo_path, org, source_orgs, filtered_orgs=None):
    """
    Detect and rewrite ivy files at the org root level (not in module/revision folders).
    These are typically at: /{repo_path}/{org}/ivys/ivy-{version}.xml
    Returns count of files rewritten.
    """
    rewritten = 0
    org_ivys_path = f"/{normalize_path(repo_path)}/{org}/ivys"
    children = get_storage_children(client, org_ivys_path)
    
    for child in children:
        if not child.get("folder", False):
            filename = child.get("uri", "").strip("/")
            if filename.endswith(".xml"):
                ivy_path = f"{org_ivys_path}/{filename}"
                response = client.request("GET", ivy_path)
                if not response.success:
                    continue
                
                xml_text = response.text
                updated_xml_text = xml_text
                changed = False
                
                new_xml_text = re.sub(
                    r'\borganisation="([^"]*)"',
                    lambda m: m.group(0) if (filtered_orgs and m.group(1) in filtered_orgs) else f'organisation="{org}"',
                    updated_xml_text
                )
                new_xml_text = re.sub(
                    r'\borg="([^"]*)"',
                    lambda m: m.group(0) if (filtered_orgs and m.group(1) in filtered_orgs) else f'org="{org}"',
                    new_xml_text
                )
                if new_xml_text != updated_xml_text:
                    updated_xml_text = new_xml_text
                    changed = True
                
                if changed:
                    put_response = client.request("PUT", ivy_path, body=updated_xml_text)
                    if put_response.success:
                        LOG.info("Rewrote org-level ivy file: %s", ivy_path)
                        rewritten += 1
                    else:
                        LOG.warning("Failed to rewrite org-level ivy file: %s", ivy_path)
    
    return rewritten


def rewrite_destination_ivy(client, repo_path, destination_org, module_name, revision, source_orgs, filtered_orgs=None):
    """
    Rewrite organization values in an existing destination ivy xml file.

    Behavior:
    - Fetch destination ivy xml.
    - Replace each source org occurrence in attribute form with destination org.
    - Upload updated content only when at least one replacement is made.
    """
    ivy_path = f"/{normalize_path(repo_path)}/{destination_org}/{module_name}/{revision}/ivys/ivy-{revision}.xml"
    response = client.request("GET", ivy_path)
    if not response.success:
        raise RuntimeError(f"Unable to fetch destination ivy xml: {ivy_path} status={response.status}")

    xml_text = response.text
    updated_xml_text = xml_text
    changed = False

    new_xml_text = re.sub(
        r'\borganisation="([^"]*)"',
        lambda m: m.group(0) if (filtered_orgs and m.group(1) in filtered_orgs) else f'organisation="{destination_org}"',
        updated_xml_text
    )
    new_xml_text = re.sub(
        r'\borg="([^"]*)"',
        lambda m: m.group(0) if (filtered_orgs and m.group(1) in filtered_orgs) else f'org="{destination_org}"',
        new_xml_text
    )
    if new_xml_text != updated_xml_text:
        updated_xml_text = new_xml_text
        changed = True

    if changed:
        put_response = client.request("PUT", ivy_path, body=updated_xml_text)
        if not put_response.success:
            raise RuntimeError(f"Unable to update destination ivy xml: {ivy_path} status={put_response.status}")

    return changed


def fetch_ivy_xml(client, repo_path, org, module_name, revision):
    """Fetch and return ivy xml text for a module revision, or None on failure."""
    ivy_path = f"/{normalize_path(repo_path)}/{org}/{module_name}/{revision}/ivys/ivy-{revision}.xml"
    response = client.request("GET", ivy_path)
    if not response.success:
        return None
    return response.text


def validate_json_branch_entry(client, entry):
    """Return list of problems found for one JSON branch entry."""
    problems = []

    if entry.get("_partial"):
        filled = "module" if entry["module"] else "revision"
        missing = "revision" if entry["module"] else "module"
        problems.append(f"{filled} is provided but {missing} is missing — both must be filled or both left empty")
        return problems

    repo_path = normalize_path(entry["repo_path"])
    source_org = entry["source_org"].strip()
    module = entry["module"].strip()
    revision = entry["revision"].strip()
    requested_date = entry["date"].strip()

    if requested_date and revision:
        problems.append("date and revision cannot both be provided")
        return problems

    if requested_date and not module:
        problems.append("date requires a module")
        return problems

    if not storage_path_exists(client, repo_path):
        problems.append(f"repo_path not found/inaccessible: {repo_path}")
        return problems

    if not storage_path_exists(client, f"{repo_path}/{source_org}"):
        problems.append(f"source_org not found under repo_path: {source_org}")
        return problems

    # Full-org branch: module/revision intentionally empty.
    if module == "" and revision == "":
        if requested_date:
            problems.append("date cannot be used for a full-org copy")
        return problems

    if requested_date:
        try:
            selected_revision = select_revision_by_date(
                client, repo_path, source_org, module, requested_date
            )
        except ValueError as ex:
            problems.append(str(ex))
            return problems
        if selected_revision is None:
            problems.append(
                f"no revision found for module '{module}' on date '{requested_date}'"
            )
            return problems
        entry["revision"] = selected_revision
        revision = selected_revision

    module_root = f"{repo_path}/{source_org}/{module}"
    if not storage_path_exists(client, module_root):
        problems.append(f"module not found under source_org: {module}")
        return problems

    revision_root = f"{module_root}/{revision}"
    if not storage_path_exists(client, revision_root):
        problems.append(f"revision not found under module: {revision}")
        return problems

    # Explicit ivy presence check for targeted/dependency mode.
    if not fetch_ivy_xml(client, repo_path, source_org, module, revision):
        problems.append(f"ivy xml not found for module/revision: {module}/{revision}")

    return problems


def resolve_dependencies(client, repo_path, source_orgs, module_name, revision, visited=None, filtered_orgs=None):
    """
    Recursively resolve all transitive dependencies of a module revision.

    Only follows dependencies whose org is in source_orgs, so unrelated orgs
    are never pulled in. Returns a set of (source_org, module_name, revision) tuples.
    """
    if visited is None:
        visited = set()

    result = set()

    # Find which source org this module lives in
    found_org = None
    xml_text = None
    for org in source_orgs:
        xml_text = fetch_ivy_xml(client, repo_path, org, module_name, revision)
        if xml_text:
            found_org = org
            break

    if not found_org:
        LOG.warning("Could not find ivy xml for %s/%s in any source org", module_name, revision)
        return result

    key = (found_org, module_name, revision)
    if key in visited:
        return result
    visited.add(key)
    result.add(key)

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as ex:
        LOG.warning("Failed to parse ivy xml for %s/%s: %s", module_name, revision, ex)
        return result

    for dep in root.iter("dependency"):
        dep_org = dep.get("org", "")
        dep_name = dep.get("name", "")
        dep_rev = dep.get("rev", "")

        if not dep_name or not dep_rev:
            continue

        child_key = (dep_org, dep_name, dep_rev)
        if child_key not in visited:
            if filtered_orgs and dep_org in filtered_orgs:
                LOG.info("Skipping filtered dep: %s/%s/%s", dep_org, dep_name, dep_rev)
                continue
            # Search dep's stated org first, then fall back to source_orgs.
            dep_search_orgs = [dep_org] if dep_org else []
            for o in source_orgs:
                if o not in dep_search_orgs:
                    dep_search_orgs.append(o)
            LOG.info("Following dependency: %s/%s/%s", dep_org, dep_name, dep_rev)
            result.update(resolve_dependencies(client, repo_path, dep_search_orgs, dep_name, dep_rev, visited, filtered_orgs))

    return result


def discover_module_revisions(client, repo_path, source_org):
    """Discover (module, revision) pairs under repo_path/source_org using storage API."""
    # Discovery walks exactly two folder levels:
    # source_org -> module -> revision, then validates ivy existence per revision.
    discovered = []
    source_root = f"{normalize_path(repo_path)}/{source_org}"

    for module_entry in get_storage_children(client, source_root):
        if not module_entry.get("folder", False):
            continue
        module_name = child_name(module_entry.get("uri", ""))
        if not module_name:
            continue

        module_root = f"{source_root}/{module_name}"
        for rev_entry in get_storage_children(client, module_root):
            if not rev_entry.get("folder", False):
                continue
            revision = child_name(rev_entry.get("uri", ""))
            if not revision:
                continue

            if ivy_exists(client, repo_path, source_org, module_name, revision):
                discovered.append((module_name, revision))
            else:
                LOG.debug("Skipping %s/%s because ivy file was not found", module_name, revision)

    return discovered


def run_single_migration(client, options, repo_path, source_orgs, destination_org, module, revision, follow_deps_mode, filtered_orgs=None):
    """Run one migration job and return summary counts."""
    LOG.info("Starting migration entry")
    LOG.info(
        "repo_path=%s source_orgs=%s destination_org=%s module=%s revision=%s follow_deps=%s dry_run=%s rewrite_only=%s",
        repo_path,
        ",".join(source_orgs),
        destination_org,
        module,
        revision,
        follow_deps_mode,
        options.dry_run,
        options.rewrite_only,
    )

    discovered = []
    resolved_deps = []
    resolved_all = []  # full set used for rewriting — always includes root
    root_module = module.strip() if module else ""
    root_revision = revision.strip() if revision else ""

    if root_module and root_revision and follow_deps_mode:
        # Dependency-following mode: resolve only the transitive dep graph of the given module.
        LOG.info("Dependency-following mode for module=%s revision=%s", root_module, root_revision)
        resolved = resolve_dependencies(client, repo_path, source_orgs, root_module, root_revision, filtered_orgs=filtered_orgs)
        LOG.info("Resolved %s module revisions via dependency graph", len(resolved))
        resolved_all = sorted(resolved, key=lambda x: (x[0], x[1], x[2]))
        # Copy list excludes root when it already exists; rewrite list (resolved_all) always includes it.
        root_exists_in_destination = ivy_exists(client, repo_path, destination_org, root_module, root_revision)
        if root_exists_in_destination:
            resolved_deps = sorted(
                [x for x in resolved if not (x[1] == root_module and x[2] == root_revision)],
                key=lambda x: (x[0], x[1], x[2])
            )
            LOG.info("Dependency modules to process (excluding root): %s", len(resolved_deps))
        else:
            resolved_deps = resolved_all
            LOG.info("Dependency modules to process (including root module copy): %s", len(resolved_deps))
        for src_org, mod_name, rev in resolved_deps:
            discovered.append((src_org, mod_name, rev))
    elif root_module and root_revision:
        # Targeted mode bypasses broad discovery and processes exactly one module/revision.
        discovered.append((None, root_module, root_revision))
        LOG.info("Targeted mode enabled for module=%s revision=%s", root_module, root_revision)
    elif options.rewrite_only:
        # Rewrite-only mode discovers existing destination modules and updates ivy xml in place.
        found = discover_module_revisions(client, repo_path, destination_org)
        LOG.info("Discovered %s destination module revisions for rewrite-only mode", len(found))
        for module_name, revision in found:
            discovered.append((None, module_name, revision))
        discovered = sorted(list(set(discovered)), key=lambda x: (x[1], x[2]))
    else:
        # Standard mode discovers source org modules, copies to destination, then rewrites ivy xml.
        for source_org in source_orgs:
            found = discover_module_revisions(client, repo_path, source_org)
            LOG.info("Discovered %s module revisions from source_org=%s", len(found), source_org)
            for module_name, revision in found:
                discovered.append((source_org, module_name, revision))

        discovered = sorted(list(set(discovered)), key=lambda x: (x[0], x[1], x[2]))

    if options.limit > 0:
        discovered = discovered[:options.limit]

    LOG.info("Discovered %s module revisions", len(discovered))

    processed = 0
    skipped_existing = 0
    failures = 0
    changed = 0

    for source_org, module_name, revision in discovered:
        # Skip-if-existing applies only to copy mode; rewrite-only must inspect existing files.
        if (not options.rewrite_only) and options.skip_existing and ivy_exists(client, repo_path, destination_org, module_name, revision):
            skipped_existing += 1
            LOG.info("Skip existing destination module: %s %s", module_name, revision)
            continue
        
        # With --follow_deps, always skip copying if module already exists (but still rewrite it later)
        if follow_deps_mode and ivy_exists(client, repo_path, destination_org, module_name, revision):
            LOG.info("Skip existing destination module (follow_deps mode): %s %s", module_name, revision)
            continue

        LOG.info("Process module=%s revision=%s", module_name, revision)

        if options.pause:
            input("Press Enter to continue...")

        if options.dry_run:
            if options.rewrite_only:
                LOG.info("DRY RUN rewrite-only destination ivy %s/%s in org %s", module_name, revision, destination_org)
            else:
                LOG.info("DRY RUN copy+rewrite %s/%s -> %s", source_org, module_name, destination_org)
            processed += 1
            continue

        try:
            if options.rewrite_only:
                if rewrite_destination_ivy(client, repo_path, destination_org, module_name, revision, source_orgs, filtered_orgs):
                    changed += 1
            else:
                mod_copy.reorg_module(
                    client,
                    repo_path,
                    module_name,
                    source_org,
                    revision,
                    destination_org,
                    filtered_orgs,
                )
            processed += 1
        except Exception as ex:
            failures += 1
            LOG.exception("Failed module=%s revision=%s error=%s", module_name, revision, ex)

    LOG.info("Finished auto org migration")
    LOG.info("processed=%s changed=%s skipped_existing=%s failures=%s", processed, changed, skipped_existing, failures)

    # Second pass: rewrite ivy files
    if not options.dry_run and not options.rewrite_only:
        if follow_deps_mode:
            # Rewrite all resolved modules including root so all org= attributes are updated.
            LOG.info("Starting second pass to rewrite resolved dependency modules")
            rewrite_processed = 0
            rewrite_changed = 0
            rewrite_failures = 0
            
            for src_org, module_name, revision in resolved_all:
                if options.pause:
                    input("Press Enter to continue rewriting...")
                
                try:
                    if rewrite_destination_ivy(client, repo_path, destination_org, module_name, revision, source_orgs, filtered_orgs):
                        rewrite_changed += 1
                    rewrite_processed += 1
                except Exception as ex:
                    rewrite_failures += 1
                    LOG.exception("Failed to rewrite module=%s revision=%s error=%s", module_name, revision, ex)
            
            LOG.info("Rewrite pass completed: processed=%s changed=%s failures=%s", rewrite_processed, rewrite_changed, rewrite_failures)
            failures += rewrite_failures
            
            # Also rewrite org-level ivy files if using --follow_deps
            LOG.info("Checking for org-level ivy files to rewrite")
            org_level_changed = rewrite_org_level_ivy(client, repo_path, destination_org, source_orgs, filtered_orgs)
            LOG.info("Org-level ivy files rewritten: %s", org_level_changed)
        else:
            # Standard mode: rewrite all existing modules in destination org
            LOG.info("Starting second pass to rewrite all existing destination modules")
            existing_modules = discover_module_revisions(client, repo_path, destination_org)
            LOG.info("Discovered %s existing modules in destination org for rewriting", len(existing_modules))
            
            rewrite_processed = 0
            rewrite_changed = 0
            rewrite_failures = 0
            
            for module_name, revision in existing_modules:
                if options.pause:
                    input("Press Enter to continue rewriting...")
                
                try:
                    if rewrite_destination_ivy(client, repo_path, destination_org, module_name, revision, source_orgs, filtered_orgs):
                        rewrite_changed += 1
                    rewrite_processed += 1
                except Exception as ex:
                    rewrite_failures += 1
                    LOG.exception("Failed to rewrite module=%s revision=%s error=%s", module_name, revision, ex)
            
            LOG.info("Rewrite pass completed: processed=%s changed=%s failures=%s", rewrite_processed, rewrite_changed, rewrite_failures)
            failures += rewrite_failures

    return {
        "processed": processed,
        "changed": changed,
        "skipped_existing": skipped_existing,
        "failures": failures,
    }


def main():
    """
    Main execution flow:
    - Parse and validate arguments.
    - In JSON mode, process each row with duplicate destination checks.
    - In single mode, run one migration request from CLI args.
    """
    options = get_arguments()

    client = rest.Client(options.art_server, crt=options.crt)
    client.auth = (options.user_name, options.user_password)

    if options.branches_json:
        entries, filtered_orgs = load_branch_entries(options.branches_json)
        if not entries:
            LOG.warning("No valid entries found in JSON config: %s", options.branches_json)
            return

        duplicates = duplicate_destination_entries(entries)
        skipped_rows = set()
        if duplicates:
            LOG.error("Duplicate destination orgs found in JSON. Duplicate destination rows will be skipped.")
            duplicate_lines = []
            for _, dup_entries in duplicates.items():
                LOG.error("Duplicate destination_org=%s appears %s times:", dup_entries[0]["destination_org"], len(dup_entries))
                duplicate_lines.append(
                    f"destination_org={dup_entries[0]['destination_org']} appears {len(dup_entries)} times"
                )
                for entry in dup_entries:
                    skipped_rows.add(entry["row"])
                    LOG.error(
                        "  row=%s repo_path=%s source_org=%s destination_org=%s module=%s revision=%s",
                        entry["row"],
                        entry["repo_path"],
                        entry["source_org"],
                        entry["destination_org"],
                        entry["module"],
                        entry["revision"],
                    )
                    duplicate_lines.append(
                        f"  row={entry['row']} repo_path={entry['repo_path']} source_org={entry['source_org']} "
                        f"destination_org={entry['destination_org']} module={entry['module']} revision={entry['revision']}"
                    )
            LOG.error("Fix duplicates and rerun. Both/all duplicate destination rows were skipped.")

            print("")
            print("Duplicates detected:")
            for line in duplicate_lines:
                print(line)
            print("Press Enter to continue. Note: the script will skip duplicates.")
            input("")

        invalid_rows = set()
        invalid_messages = []
        for entry in entries:
            if entry["row"] in skipped_rows:
                continue

            problems = validate_json_branch_entry(client, entry)
            if problems:
                invalid_rows.add(entry["row"])
                invalid_messages.append(
                    (
                        entry["destination_org"],
                        entry["row"],
                        entry["repo_path"],
                        entry["source_org"],
                        entry["module"],
                        entry["revision"],
                        problems,
                    )
                )

        if invalid_messages:
            print("")
            print("Invalid/missing branch values detected:")
            for destination_org, row, repo_path, source_org, module, revision, problems in invalid_messages:
                print(
                    f"destination_org={destination_org} row={row} repo_path={repo_path} "
                    f"source_org={source_org} module={module} revision={revision}"
                )
                for problem in problems:
                    print(f"  - {problem}")

            print("")
            action = input(
                "Type END to stop now, or press Enter to continue (invalid branches will be skipped): "
            ).strip().lower()
            if action == "end":
                LOG.info("Program stopped by user after invalid branch validation.")
                return

        total_processed = 0
        total_changed = 0
        total_skipped_existing = 0
        total_failures = 0

        for entry in entries:
            if entry["row"] in skipped_rows:
                continue
            if entry["row"] in invalid_rows:
                continue

            full_org_copy = (entry["module"] == "" and entry["revision"] == "")
            if full_org_copy and not confirm_full_org_copy_entry(entry):
                LOG.info("Skipped full-org row %s by user choice", entry["row"])
                continue

            source_orgs = parse_source_orgs(entry["source_org"], "")
            if not source_orgs:
                LOG.warning("Skipping row %s due to empty source org", entry["row"])
                continue

            summary = run_single_migration(
                client,
                options,
                normalize_path(entry["repo_path"]),
                source_orgs,
                entry["destination_org"],
                entry["module"],
                entry["revision"],
                not full_org_copy,
                filtered_orgs,
            )
            total_processed += summary["processed"]
            total_changed += summary["changed"]
            total_skipped_existing += summary["skipped_existing"]
            total_failures += summary["failures"]

        LOG.info(
            "JSON batch complete: processed=%s changed=%s skipped_existing=%s failures=%s",
            total_processed,
            total_changed,
            total_skipped_existing,
            total_failures,
        )
        return

    repo_path = normalize_path(options.repo_path)
    destination_org = options.destination_org.strip()
    source_orgs = parse_source_orgs(options.source_org, options.source_orgs)

    if not repo_path or not destination_org or not source_orgs:
        raise ValueError(
            "Single-run mode requires --repo_path, --source_org or --source_orgs, and --destination_org. "
            "Use --branches_json for multi-row JSON mode."
        )

    run_single_migration(
        client,
        options,
        repo_path,
        source_orgs,
        destination_org,
        options.module,
        options.revision,
        options.follow_deps,
    )


if __name__ == "__main__":
    LOG_FORMAT = "%(asctime)-15s | %(name)s.%(funcName)-20s | %(levelname)-10s | %(message)s"
    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)
    main()
