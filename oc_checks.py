#!/usr/bin/env python3
"""Read-only OpenShift checks. Use --file to run offline without oc."""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path


def conditions(status):
    return {c["type"]: c for c in status.get("conditions", [])}


def flags(status, expected):
    by_type = conditions(status)
    issues = []
    for key, target in expected.items():
        current = by_type.get(key, {})
        value = current.get("status", "Missing")
        if value != target:
            reason = current.get("reason")
            issues.append(f"{key}={value}" + (f" ({reason})" if reason else ""))
    return issues


def operators(obj):
    """Report unavailable, degraded or progressing cluster operators."""
    return flags(obj.get("status", {}), {
        "Available": "True", "Degraded": "False", "Progressing": "False"
    })


def pools(obj):
    """Check machine config pool convergence and intentional pauses."""
    s = obj.get("status", {})
    issues = flags(s, {"Updated": "True", "Updating": "False", "Degraded": "False"})
    if obj["spec"].get("paused"):
        issues.append("paused")
    total = s.get("machineCount")
    if total is None:
        issues.append("machineCount=Missing")
    else:
        for key in ("readyMachineCount", "updatedMachineCount"):
            if s.get(key) != total:
                issues.append(f"{key}={s.get(key, '?')}/{total}")
    if s.get("degradedMachineCount", 0):
        issues.append(f"degradedMachineCount={s['degradedMachineCount']}")
    return issues


def pods(obj):
    """Show unready pods, blocked init containers and repeated restarts."""
    s = obj.get("status", {})
    phase = s.get("phase", "Unknown")
    if phase == "Succeeded":
        return []
    issues = []
    if phase != "Running":
        issues.append("phase=" + phase)
    if phase in ("Running", "Pending"):
        issues.extend(flags(s, {"Ready": "True"}))
    if obj["metadata"].get("deletionTimestamp"):
        issues.append("terminating")
    for group in ("initContainerStatuses", "containerStatuses"):
        for container in s.get(group, []):
            state = container.get("state", {})
            count = container.get("restartCount", 0)
            details = []
            if "waiting" in state:
                details.append(state["waiting"].get("reason") or "waiting")
            if "terminated" in state and state["terminated"].get("exitCode") != 0:
                details.append(state["terminated"].get("reason") or "terminated")
            if count >= 3:
                details.append(f"restarts={count}")
                last = container.get("lastState", {}).get("terminated", {}).get("reason")
                if last:
                    details.append("last=" + last)
            if details:
                issues.append(container["name"] + ": " + ", ".join(details))
    return issues


def rollouts(obj):
    """Compare desired replicas with the latest observed Deployment state."""
    spec, s = obj["spec"], obj.get("status", {})
    wanted = spec.get("replicas", 1)
    issues = []
    if spec.get("paused"):
        issues.append("paused")
    if s.get("observedGeneration", -1) < obj["metadata"]["generation"]:
        issues.append("new generation not yet observed")
    for field in ("replicas", "updatedReplicas", "readyReplicas", "availableReplicas"):
        if s.get(field, 0) != wanted:
            issues.append(f"{field}={s.get(field, 0)}/{wanted}")
    progress = conditions(s).get("Progressing", {})
    if progress.get("status") == "False":
        issues.append(progress.get("reason") or "Progressing=False")
    return issues


def claims(obj):
    """List unbound claims, deletion and resize conditions."""
    s = obj.get("status", {})
    issues = []
    if s.get("phase") != "Bound":
        sc = obj["spec"].get("storageClassName")
        label = "<unspecified>" if sc is None else sc or "<none>"
        issues.append(f"phase={s.get('phase', 'Unknown')} class={label}")
    if obj["metadata"].get("deletionTimestamp"):
        issues.append("terminating")
    for c in s.get("conditions", []):
        if c["type"] in ("Resizing", "FileSystemResizePending") and c.get("status") == "True":
            issues.append(c["type"])
    return issues


def routes(obj):
    """Inspect route admission separately for each reporting router."""
    ingress = obj.get("status", {}).get("ingress") or []
    if not ingress:
        return ["no ingress status"]
    issues = []
    for router in ingress:
        for item in flags(router, {"Admitted": "True"}):
            issues.append(f"{router.get('routerName', '?')}: {item}")
    return issues


# name -> (oc resource, Kubernetes kind, project scoped)
CHECKS = {
    "operators": ("clusteroperators.config.openshift.io", "ClusterOperator", False),
    "pools": ("machineconfigpools.machineconfiguration.openshift.io", "MachineConfigPool", False),
    "pods": ("pods", "Pod", True),
    "rollouts": ("deployments.apps", "Deployment", True),
    "claims": ("persistentvolumeclaims", "PersistentVolumeClaim", True),
    "routes": ("routes.route.openshift.io", "Route", True),
}
HANDLERS = {fn.__name__: fn for fn in (operators, pools, pods, rollouts, claims, routes)}


def read_list(args):
    resource, kind, scoped = CHECKS[args.check]
    if args.file:
        if args.namespace:
            raise ValueError("--file reads the entire list; omit -n")
        raw = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
    else:
        if scoped != bool(args.namespace):
            raise ValueError("specify -n PROJECT" if scoped else "cluster check: omit -n")
        command = ["oc", "get", resource, "-o", "json", "--request-timeout=20s"]
        if scoped:
            if not re.fullmatch(r"[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?", args.namespace):
                raise ValueError("invalid project name")
            command += ["-n", args.namespace]
        raw = subprocess.run(command, check=True, stdout=subprocess.PIPE,
                             timeout=60, encoding="utf-8").stdout
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("kind") not in ("List", kind + "List"):
        raise ValueError(f"expected a {kind}List or List from oc get -o json")
    if data.get("metadata", {}).get("continue"):
        raise ValueError("partial response: provide a complete list")
    items = data["items"]
    if not isinstance(items, list):
        raise ValueError("items must be a list")
    for obj in items:
        if obj.get("kind", kind if data["kind"] == kind + "List" else None) != kind:
            raise ValueError(f"wrong item kind for {args.check}")
    return items


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=" | ".join(
        name + ": " + fn.__doc__ for name, fn in HANDLERS.items()))
    parser.add_argument("check", choices=CHECKS)
    parser.add_argument("-n", "--namespace", help="explicit project for live namespaced checks")
    parser.add_argument("--file", metavar="PATH", help="offline JSON list, or - for stdin")
    args = parser.parse_args()
    try:
        items = read_list(args)
        findings = []
        for obj in items:
            meta = obj["metadata"]
            name = "/".join(filter(None, (meta.get("namespace"), meta["name"])))
            issues = HANDLERS[args.check](obj)
            if issues:
                findings.append(f"REVIEW {name}  " + "; ".join(issues))
        for line in sorted(findings):
            print(line)
        print(f"{args.check}: {len(items)} checked, {len(findings)} to review")
        return int(bool(findings))
    except (OSError, ValueError, TypeError, KeyError, AttributeError,
            subprocess.SubprocessError) as error:
        print(f"Check failed: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
