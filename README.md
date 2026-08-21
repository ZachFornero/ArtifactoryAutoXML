# CICDTools

DevOps-related tools for maintaining repositories, source control, continuous integration, and continuous deployment, such as code freezes, branch maintenance, and release automation.

# ArtifactoryAutoBranch Overview
ArtifactoryAutoBranch allows you to create a single branch or multiple branches through the JSON file called branches.json.
This README contains the following:
- How to run the script
- Features of the script, such as how copying and editing behave
- How to format the branches.json entries for branching
- How to run the script as a command-line argument

 
### Resources needed before using the program
- URL to Artifactory server/website
- Admin account credentials
- Artifactory API key
- A branches.json file formatted in the correct manner explained below

### How to run the script? 
First, run the script through a batch file named "Artifactory_Auto_Branch.bat". This prompts for parameters needed by the AAB program.
For the first argument, enter your Artifactory URL. For the second, enter your admin credentials and password.
For the third, the program will ask you to confirm your inputs and ask if you would like to proceed with a batch run. Once confirmed, the program runs and displays API calls for monitoring.

Current batch flow:
- Enter Artifactory URL
- Enter username
- Enter password (hidden input)
- Confirm and run JSON batch

The batch runner reads `branches.json` in the same folder as the batch/python scripts.

### HOW TO FORMAT THE BRANCH.JSON FILE
The program contains two JSON files: one named "branches.json" and another named "ExceptionTest.json".
ExceptionTest.json showcases what causes exceptions. When an exception is found, the AAB program stops and tells you what caused it.

When opening branches.json, you will see an example of a branch and a filter config.

For an example of valid branch arguments and use cases:

Let's say you want to copy the Algorithms module into a newly created org/branch named com.pcb.pftf.r15. You would have the following in branches.json:

```json
    {
        "repo_path": "ivy_lvd_firmware_library/ivy",
        "source_org": "com.ra.pcb.pftf",
        "destination_org": "com.ra.pcb.pftf.r15",
        "module": "Algorithms",
        "revision": "1.0.5354"
    }
```
This creates the branch com.ra.pcb.pftf.r15, copies all subfolders contained in the Algorithms module, and updates the XML file to use the correct org field (the org field will match the new org). It also copies any dependencies needed by the Algorithms module, including dependencies of dependencies.

The JSON file supports multi-branch processing in one run. Each object in the list is considered one branch entry.

### FILTER CONFIG SUPPORT (`filtered_orgs`)
You can add one config object to keep some dependency org fields unchanged and skip copying those deps:

```json
{"filtered_orgs":["net.sourceforge","example"]}
```

Behavior when filtered orgs are set:
- If a dependency references one of the filtered orgs, that dependency is NOT copied to the destination org.
- In rewritten ivy xml files, org/organisation fields matching filtered orgs remain unchanged.
- Non-filtered org/organisation fields are rewritten to the destination org.

Example edge case:
- `<dependency name="cjson" org="net.sourceforge" rev="1.59.1" .../>`
- with `filtered_orgs` containing `net.sourceforge`:
    - `cjson` will not be copied
    - `org="net.sourceforge"` is kept as-is in xml

### BRANCH VALIDATION / EXCEPTION HANDLING
Before processing branches, the script validates entries and shows a summary prompt when issues exist.

Checked fields include:
- `repo_path` exists and is accessible
- `source_org` exists under the repo path
- If module/revision mode is used:
    - module exists
    - revision exists
    - ivy xml exists for that module/revision
- module/revision pair integrity:
    - both must be provided OR both empty

If invalid branches are detected, the user is prompted:
- Type `END` to stop program
- Press Enter to continue and skip invalid branches

### DUPLICATE DESTINATION ORG HANDLING
If two or more branch entries have the same `destination_org`, duplicates are listed and paused.

Behavior:
- Script prints duplicate branch rows
- Prompt asks user to press Enter to continue
- All duplicate rows are skipped for that run

### COPY MODES BY BRANCH ENTRY
There are two branch modes based on `module` and `revision` values:

1. Module+revision mode (`module` and `revision` both filled)
- Copies requested module/revision into destination org under:
    - `destination_org/module/revision/...`
- Resolves and copies transitive dependencies (unless filtered orgs skip them)
- Rewrites org/organisation fields in destination ivy xml files

2. Full-org mode (`module` and `revision` both empty strings)
- Copies entire source org into destination org
- Script warns and asks for confirmation per full-org branch entry

3. Date-based module mode (`module` and `date` provided)
- Finds all revisions under the requested module in the source organization.
- Selects the most recent revision whose ivy XML timestamp matches the requested date.
- If multiple revisions were published on the same date, the revision with the latest timestamp is selected.
- Copies the selected module revision and recursively follows its dependencies using the same process as module/revision mode.
- Use `DD-MM-YY`, `DD-MM-YYYY`, or `YYYY-MM-DD` for the date. For example:

```json
{
    "repo_path": "ivy_lvd_firmware_library/ivy",
    "source_org": "com.ra.pcb.pftf.r14",
    "destination_org": "com.ra.pcb.pftf.14.4.ZachTest",
    "module": "Config_755",
    "date": "27-07-26"
}
```

`date` and `revision` cannot be used together. When `date` is used, the script uses Artifactory file metadata, including timestamps with offsets such as `-05:00`, to choose the revision.

### SCENARIO NOTES / EXPECTED BEHAVIOR
1. Destination org already exists but is empty in Artifactory browser:
- Script still runs correctly
- It uses destination org name match and copies module/dependencies into that existing org

2. Destination org does not exist yet:
- Artifactory creates folders on copy operations
- Script proceeds normally if source paths are valid

3. Destination org already has some module revisions:
- Existing revisions are detected and can be skipped based on mode/options
- Rewrite pass still updates xml fields for processed entries

4. Module has dependencies in other orgs:
- Script follows dependency org values when resolving deps
- If dep org is filtered, it is not copied and org string is preserved in xml

5. Branch with bad repo/source/module/revision:
- Branch is listed as invalid in prompt
- User can stop (`END`) or continue and skip that branch

6. Different libraries have ivy XML files with the same filename:
- Ivy XML filenames are based on the revision, such as `ivy-0.0.3061.xml`, and may not uniquely identify the library.
- The script does not download ivy XML files into one shared local folder, so files are not renamed to forms such as `ivy-0.0.3061 (1).xml`.
- Artifactory operations use the complete repository path, including the organization, module, and revision:
    - `repo_path/organization/LibraryA/0.0.3061/ivys/ivy-0.0.3061.xml`
    - `repo_path/organization/LibraryB/0.0.3061/ivys/ivy-0.0.3061.xml`
- Because the full paths are different, a dependency with the same revision as its parent library is handled separately as long as the module names are different.
- The dependency resolver identifies modules using the source organization, module name, and revision rather than the XML filename alone.

Important limitation:
- If the same module name and revision exist in more than one source organization, both copies resolve to the same destination path. The source entries should be reviewed to avoid one copy overwriting or merging with another.

### BRANCHES.JSON EXAMPLE (WITH FILTER CONFIG)

```json
[
    {"filtered_orgs":["net.sourceforge","example"]},
    {
        "repo_path": "ivy_lvd_firmware_library/ivy",
        "source_org": "com.ra.pcb.pftf",
        "destination_org": "com.ra.pcb.pftf.r15",
        "module": "Algorithms",
        "revision": "1.0.5354"
    },
    {
        "repo_path": "ivy_lvd_firmware_library/ivy",
        "source_org": "com.ra.pcb.pftf",
        "destination_org": "com.ra.pcb.pftf.r15.full",
        "module": "",
        "revision": ""
    }
]
```





### COMMAND LINE EXAMPLES 

DRY RUN TEST (NO CHANGES WILL BE APPLIED)

```powershell
python ivy_org_rewrite_auto.py -s https://nvusmeqlvdrepo.ra-int.com -n YOUR_USER -p YOUR_PASS --repo_path ivy_lvd_firmware_library/ivy --source_org com.ra.pcb.pftf.r14 --destination_org com.ra.pcb.pftf.zwft --limit 1 --dry_run
```

DRY RUN MULTI SOURCE ORGS (COMMA SEPARATED)

```powershell
python ivy_org_rewrite_auto.py -s https://nvusmeqlvdrepo.ra-int.com -n YOUR_USER -p YOUR_PASS --repo_path ivy_lvd_firmware_library/ivy --source_orgs com.ra.pcb.pftf,com.ra.pcb.pftf.r14 --destination_org com.ra.pcb.pftf.zwft --limit 1 --dry_run
```

CANARY RUN TEST (ONLY 1 MODULE WILL BE CHANGED)

```powershell
python ivy_org_rewrite_auto.py -s https://nvusmeqlvdrepo.ra-int.com -n YOUR_USER -p YOUR_PASS --repo_path ivy_lvd_firmware_library/ivy --source_org com.ra.pcb.pftf.r14 --destination_org com.ra.pcb.pftf.zwft --limit 1 --pause
```

FULL RUN (ALL MODULES WILL BE CHANGED)

```powershell
python ivy_org_rewrite_auto.py -s https://nvusmeqlvdrepo.ra-int.com -n YOUR_USER -p YOUR_PASS --repo_path ivy_lvd_firmware_library/ivy --source_org com.ra.pcb.pftf.r14 --destination_org com.ra.pcb.pftf.zwft
```

FULL RUN MULTI SOURCE ORGS

```powershell
python ivy_org_rewrite_auto.py -s https://nvusmeqlvdrepo.ra-int.com -n YOUR_USER -p YOUR_PASS --repo_path ivy_lvd_firmware_library/ivy --source_orgs com.ra.pcb.pftf,com.ra.pcb.pftf.r14 --destination_org com.ra.pcb.pftf.zwft
```

REWRITE ONLY NO COPY (LIMITED CANARY)

```powershell
python ivy_org_rewrite_auto.py -s https://nvusmeqlvdrepo.ra-int.com -n YOUR_USER -p YOUR_PASS --repo_path ivy_lvd_firmware_library/ivy --source_orgs com.ra.pcb.pftf,com.ra.pcb.pftf.r14 --destination_org com.ra.pcb.pftf.zwft --rewrite_only --limit 1 --pause
```

TARGETED REWRITE ONLY (SPECIFIC MODULE/REVISION)

```powershell
python ivy_org_rewrite_auto.py -s https://nvusmeqlvdrepo.ra-int.com -n YOUR_USER -p YOUR_PASS --repo_path ivy_lvd_firmware_library/ivy --source_orgs com.ra.pcb.pftf,com.ra.pcb.pftf.r14 --destination_org com.ra.pcb.pftf.zwft --rewrite_only --module DataElement --revision 1.0.609
```

JSON BATCH RUN (RECOMMENDED)

```powershell
python ivy_org_rewrite_auto.py -s https://nvusmeqlvdrepo.ra-int.com -n YOUR_USER -p YOUR_PASS --branches_json branches.json
```