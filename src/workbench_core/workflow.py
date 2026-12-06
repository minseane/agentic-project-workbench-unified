"""Prepare a scoped JOB and verify hash-bound artifacts."""
import zipfile

from .loader import load
from .paths import stable_read

def _check_artifacts(root, contract, entries, *, write=False, gate=None):
    items = []
    for entry in entries:
        path = entry["path"]
        try:
            if not contract.allows(path, write=write, gate=gate):
                scope = "write" if write else "read"
                raise ValueError(f"path outside JOB {scope} scope or approval gate")
            _, checksum = stable_read(root, path, entry["sha256"])
            items.append(dict(path=path, sha256=checksum, status="VERIFIED"))
        except (OSError, ValueError) as exc:
            items.append(dict(path=path, status="FAILED", reason=str(exc)))
    return items

def verify_outputs(root, contract, *, gate=None):
    items = _check_artifacts(root, contract, contract.outputs, write=True, gate=gate)
    verified = bool(items) and all(item["status"] == "VERIFIED" for item in items)
    result = dict(job_id=contract.job_id, status="VERIFIED" if verified else "FAILED",
                  outputs=items, acceptance_criteria=list(contract.acceptance_criteria),
                  verification_scope="artifact presence and SHA-256")
    if not items:
        result["reason"] = "no outputs declared in JOB"
    return result

def prepare(root, decision, contract, *, references=None, approved_roots=()):
    result = dict(job_id=contract.job_id, status=decision["status"], routing=decision, inputs=[], loaded=[])
    if decision["status"] != "SELECTED":
        return result
    decision_job_id = decision.get("job_id") or (
        decision["plan"].get("job_id") if isinstance(decision.get("plan"), dict) else None
    )
    if decision_job_id is not None and decision_job_id != contract.job_id:
        raise ValueError(
            f"routing decision job_id {decision_job_id!r} does not match contract job_id {contract.job_id!r}"
        )
    if contract.required_capabilities and decision.get("missing_capabilities"):
        raise ValueError("routing decision reported missing required capabilities")
    result["inputs"] = _check_artifacts(root, contract, contract.inputs)
    if any(item["status"] != "VERIFIED" for item in result["inputs"]):
        result.update(status="FAILED", failure="INPUT_FAILURE")
        return result
    choices = [decision["primary"], *decision["supporting"]]
    selected_ids = {item["id"] for item in choices}
    references = references or {}
    if set(references) - selected_ids:
        raise ValueError("reference supplied for an unselected Skill")
    for item in choices:
        try:
            reading = load(root, item, approved_roots=approved_roots, references=references.get(item["id"], ()),
                           contract=contract)
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            result.update(status="FAILED", failure="LOADER_FAILURE", failed_skill=item["id"], reason=str(exc))
            return result
        result["loaded"].append(dict(id=item["id"], **reading))
    result["status"] = "PREPARED"
    return result
