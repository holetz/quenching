"""A stand-in for the `az` command: one Azure Boards project whose state is a JSON file.

`run(state, argv)` answers one `az` call in process. It follows the rules the backend depends on:
a create numbers a new item every time, a patch applies whole or not at all, `remove` refuses a
field the item does not hold, and a `test /rev` that does not match refuses.

`faults` in the state file maps an operation (`create`, `patch`, `boards`) to a list consumed one per call:

- `"429"`, `"503"`, `"rejected"`: refused, nothing applied;
- `"empty"`, `"timeout"`, `"garbage"`, `"no-id"`: applied, and the answer is lost;
- `"timeout-before"`: nothing applied, and the answer is lost;
- `"ok"`: no fault.

`spoil` in the state file maps an operation, or its nth call as `query:1`, to what its answer loses
(`spoiled`), with exit 0: the faults a command does not report.

The operations `WRITES` names are the ones that change the project; `log` holds every call's.

Not named `test*.py`, therefore never collected as a test.
"""
import json
import re

ORG = "https://dev.azure.com/example"
PROJECT = "Proj"
TIMED_OUT = 124
WRITES = {"create", "patch"}
DATES = ("Microsoft.VSTS.Scheduling.StartDate", "Microsoft.VSTS.Scheduling.TargetDate")
LOST = {"empty": "", "garbage": "{cut", "no-id": "{}"}
ERRORS = {
    "429": "ERROR: (429) Too Many Requests: request was blocked",
    "503": "ERROR: 503 Service Unavailable",
    "rejected": "ERROR: VS402323: Work item type Nope does not exist in project Proj",
}


def load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def dump(path, state):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(state, fh)


def spoiled(rows, how, key="id"):
    """`rows` after a fault: `omit` ids, `twice` ids, `null` ids become null, `set` and `drop` change
    or remove fields by id (`fields/<name>` goes one level down)."""
    out = []
    for row in rows:
        ident = row.get(key)
        if ident in how.get("omit", ()):
            continue
        row = json.loads(json.dumps(row))
        for name, value in how.get("set", {}).get(str(ident), {}).items():
            head, _, rest = name.partition("/")
            (row[head] if rest else row)[rest or head] = value
        for name in how.get("drop", {}).get(str(ident), ()):
            head, _, rest = name.partition("/")
            (row[head] if rest else row).pop(rest or head)
        out += [None if ident in how.get("null", ()) else row] * (2 if ident in how.get("twice", ()) else 1)
    return out


def spoil_of(state, kind):
    """What the call just logged as `kind` loses, or {}."""
    spoil = state.get("spoil") or {}
    return spoil.get(kind) or spoil.get(f"{kind}:{state['log'].count(kind)}") or {}


def new_state(**faults):
    return {"items": {}, "next": 101, "faults": faults, "creates": 0, "log": []}


def add_item(state, number, title, description, **fields):
    """Put one work item in the state, as a create and its patches would have left it."""
    state["items"][str(number)] = {"id": number, "rev": 3, "relations": [], "fields": {
        "System.Id": number, "System.Title": title, "System.Description": description,
        "System.State": "New", "System.AreaPath": PROJECT, "System.IterationPath": PROJECT, **fields}}


def _opt(argv, name):
    return argv[argv.index(name) + 1] if name in argv else None


def _body(argv, name):
    with open(_opt(argv, name).removeprefix("@"), encoding="utf-8") as fh:
        return json.load(fh)


def _create(state, argv):
    number, today = state["next"], "2026-12-16"
    state["next"] += 1
    state["creates"] += 1
    fields = {"System.Id": number, "System.State": "New", "System.CreatedDate": today,
              "System.Title": next(a for a in argv if a.startswith("--title=")).split("=", 1)[1],
              "System.AreaPath": _opt(argv, "--area") or PROJECT,
              "System.IterationPath": _opt(argv, "--iteration") or PROJECT}
    item = {"id": number, "rev": 1, "fields": fields, "relations": []}
    state["items"][str(number)] = item
    return item


def _patch(state, argv):
    """`(item, error)`; applied on a copy, so a refused op leaves the item untouched."""
    number = re.search(r"/workitems/(\d+)\?", _opt(argv, "--uri")).group(1)
    item = json.loads(json.dumps(state["items"][number]))
    for op in _body(argv, "--body"):
        head, _, name = op["path"].lstrip("/").partition("/")
        if op["op"] == "test":
            if item["rev"] != op["value"]:
                return None, "ERROR: TF26071: the work item has been changed by someone else"
        elif head == "relations":
            if op["op"] == "remove":
                del item["relations"][int(name)]
            elif op["value"] in item["relations"]:
                return None, "ERROR: TF201036: the relation already exists"
            else:
                item["relations"].append(op["value"])
                if op["value"]["rel"] == "System.LinkTypes.Hierarchy-Reverse":
                    item["fields"]["System.Parent"] = int(op["value"]["url"].rsplit("/", 1)[1])
        elif head == "fields" and op["op"] == "remove":
            if name not in item["fields"]:
                return None, f"ERROR: the path /fields/{name} does not exist"
            del item["fields"][name]
        elif head == "fields":
            value = op["value"]
            if name == "System.AssignedTo":
                value = {"displayName": "Somebody", "uniqueName": value}
            item["fields"][name] = f"{value}T03:00:00Z" if name in DATES else value
    item["rev"] += 1
    state["items"][number] = item
    return item, None


def _query(state, wiql):
    tag = re.search(r"\[System.Tags\] CONTAINS '([^']*)'", wiql)
    area = re.search(r"\[System.AreaPath\] = '([^']*)'", wiql)
    rows = [i for i in state["items"].values()
            if (not area or i["fields"]["System.AreaPath"] == area.group(1))
            and (not tag or tag.group(1) in i["fields"].get("System.Tags", "").split("; "))]
    # `az` prints nothing at all for a query that matches nothing.
    return json.dumps([{"id": i["id"]} for i in rows]) if rows else ""


def _answer(state, argv):
    if argv[:3] == ["boards", "work-item", "create"]:
        return "create", lambda: (_create(state, argv), None)
    if argv[0] == "rest" and _opt(argv, "--method") == "PATCH":
        return "patch", lambda: _patch(state, argv)
    if argv[:3] == ["boards", "work-item", "show"]:
        return "show", lambda: (state["items"][_opt(argv, "--id")], None)
    if argv[:3] == ["devops", "configure", "--list"]:
        return "defaults", lambda: (f"organization = {ORG}\nproject = {PROJECT}\n", None)
    if argv[:3] == ["devops", "project", "show"]:
        return "project", lambda: ({"name": PROJECT}, None)
    if argv[:2] == ["boards", "query"]:
        return "query", lambda: (_query(state, _opt(argv, "--wiql")), None)
    if argv[:2] == ["devops", "invoke"] and _opt(argv, "--resource") == "boards":
        one = any(a.startswith("id=") for a in argv)
        return "boards", lambda: (
            {"allowedMappings": {"x": ["User Story"]},
             "fields": {"columnField": {"referenceName": "WEF_1_Kanban.Column"}}} if one
            else {"value": [{"id": "b1", "name": "Stories"}]}, None)
    if argv[:2] == ["devops", "invoke"] and _opt(argv, "--resource") == "workitemsbatch":
        ids = _body(argv, "--in-file")["ids"]
        gone = [i for i in ids if str(i) not in state["items"]]
        if gone:
            return "batch", lambda: (None, f"ERROR: TF401232: Work item {gone[0]} does not "
                                           "exist, or you do not have permissions to read it.")
        return "batch", lambda: ({"value": [state["items"][str(i)] for i in ids]}, None)
    raise AssertionError(f"unexpected az call: {argv}")


def run(path, argv):
    """`(exit code, stdout, stderr)` of one `az` call over the state at `path`."""
    state, argv = load(path), [a for a in argv if a != "--only-show-errors"]
    kind, act = _answer(state, argv)
    state["log"].append(kind)
    queue = state["faults"].get(kind) or []
    fault = queue.pop(0) if queue else "ok"
    if fault in ERRORS or fault == "timeout-before":
        dump(path, state)
        return (1, "", ERRORS[fault]) if fault in ERRORS else (TIMED_OUT, "", "timed out")
    result, error = act()
    how = spoil_of(state, kind)
    if how and not error:
        if "raw" in how:
            result = how["raw"]
        elif kind == "query":
            result = json.dumps(spoiled(json.loads(result or "[]"), how))
        else:
            result = {**result, "value": spoiled(result["value"], how)}
    dump(path, state)
    if error:
        return 1, "", error
    if fault == "timeout":
        return TIMED_OUT, "", "timed out"
    if fault in LOST:
        return 0, LOST[fault], ""
    return 0, result if isinstance(result, str) else json.dumps(result), ""
