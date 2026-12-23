"""Whether an Azure DevOps branch validates its PRs: the build policies that APPLY to it.

Read with Git's "Policy Configurations - Get" (`repositoryId` + `refName`), which returns what
applies, project-wide and prefix-scoped policies included. `az repos policy list --branch` sends
the legacy `scope` parameter, which matches no hierarchy, so it would report "no policy" for a
branch a wider policy holds.
https://learn.microsoft.com/en-us/rest/api/azure/devops/git/policy-configurations/get?view=azure-devops-rest-7.1
https://learn.microsoft.com/en-us/rest/api/azure/devops/policy/configurations/list?view=azure-devops-rest-7.1

`present`: an enabled, blocking policy with no path filter · `unenforced`: policies exist and none
holds every PR · `absent`: none applies · `unreadable`: nothing is claimed either way.
"""
from __future__ import annotations

import json
from typing import Callable
from urllib.parse import quote

from quenching.common.remote import azure_target
from quenching.git.azure_pull import AZURE_DEVOPS_RESOURCE, BUILD_POLICY

Tool = Callable[..., "tuple[int, str, str]"]


def _get(tool: Tool, cwd: str, url: str) -> tuple[dict | None, str]:
    code, out, err = tool(cwd, "az", "rest", "--method=get", f"--url={url}",
                          f"--resource={AZURE_DEVOPS_RESOURCE}", "--output=json")
    try:
        data = json.loads(out) if code == 0 else None
    except json.JSONDecodeError:
        data = None
    if not isinstance(data, dict):
        return None, (err or out).strip() or "az returned no readable answer"
    return data, ""


def _weakness(config: object) -> tuple[str, str | None] | None:
    """`(name, why it does not hold every PR | None when it does)`; None when unreadable."""
    if not isinstance(config, dict):
        return None
    settings = config.get("settings")
    enabled, blocking = config.get("isEnabled"), config.get("isBlocking")
    if not isinstance(settings, dict) or not isinstance(enabled, bool) or not isinstance(blocking, bool):
        return None
    paths = settings.get("filenamePatterns") or []
    if not isinstance(paths, list):
        return None
    name = str(settings.get("displayName") or config.get("id") or "build policy")
    why = [text for applies, text in (
        (not enabled, "disabled"), (not blocking, "not blocking"),
        (bool(paths), f"limited to paths {', '.join(str(p) for p in paths)}")) if applies]
    return name, ", ".join(why) or None


def _judge(configs: list) -> dict:
    weak, malformed = [], False
    for config in configs:
        if isinstance(config, dict):
            kind = config.get("type")
            if config.get("isDeleted") is True:
                continue
            if isinstance(kind, dict) and kind.get("id") and kind["id"] != BUILD_POLICY:
                continue
            if not isinstance(kind, dict) or not kind.get("id"):
                malformed = True
                continue
        found = _weakness(config)
        if found is None:
            malformed = True
        elif found[1] is None:
            return {"state": "present"}
        else:
            weak.append({"name": found[0], "why": found[1]})
    if malformed:
        return {"state": "unreadable", "why": "a policy configuration came back malformed"}
    return {"state": "unenforced", "policies": weak} if weak else {"state": "absent"}


def read(tool: Tool, cwd: str, remote_url: str, branch: str) -> dict:
    """`{state, ...}` for `branch`; two `az rest` GETs and no write. `tool` is preflight's runner."""
    found = azure_target(remote_url)
    if not found:
        return {"state": "unreadable", "why": "the remote names no Azure DevOps repository"}
    org, project, repository = found
    base = f"{org}/{quote(project, safe='')}/_apis/git"
    repo, why = _get(tool, cwd, f"{base}/repositories/{quote(repository, safe='')}?api-version=7.1")
    if repo is None or not repo.get("id"):
        return {"state": "unreadable", "why": why or "the repository came back without an id"}
    listed, why = _get(tool, cwd, f"{base}/policy/configurations?repositoryId={repo['id']}"
                                  f"&refName={quote(f'refs/heads/{branch}')}"
                                  f"&policyType={BUILD_POLICY}&api-version=7.1")
    if listed is None or not isinstance(listed.get("value"), list):
        return {"state": "unreadable", "why": why or "the policy list has no `value`"}
    verdict = _judge(listed["value"])
    verdict["repositoryId"] = repo["id"]
    return verdict


def describe(verdict: dict, remote_url: str, branch: str) -> tuple[str, str | None]:
    """`(the sentence for the `ci` check, the warning with its remedy | None)`."""
    state = verdict["state"]
    if state == "present":
        return f"a blocking build policy validates PRs into {branch}", None
    if state == "unreadable":
        text = (f"could not read the build policies of {branch} ({verdict['why']}): "
                "whether its PRs are validated is unknown")
        return text, text
    org, project, _repository = azure_target(remote_url)
    effect = "an auto-complete PR can merge with no build"
    if state == "absent":
        text = f"no build policy applies to {branch}: its PRs are not validated, and {effect}"
        remedy = ("create one: az repos policy build create "
                  f"--org={org} --project=\"{project}\" --repository-id={verdict['repositoryId']} "
                  f"--branch={branch} --build-definition-id=<pipeline-id> "
                  "--display-name=\"PR validation\" --blocking=true --enabled=true "
                  "--manual-queue-only=false --queue-on-source-update-only=true --valid-duration=0")
    else:
        listed = "; ".join(f"{p['name']}: {p['why']}" for p in verdict["policies"])
        text = f"no build policy holds every PR into {branch} ({listed}), so {effect}"
        remedy = ("enable it, make it required and drop its path filter in Project settings > "
                  "Repositories > Policies, or with az repos policy build update")
    return text, f"{text}; {remedy}"
