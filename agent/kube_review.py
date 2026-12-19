#!/usr/bin/env python3
"""Kube Review: independent, read-only Kubernetes and OpenShift advisor."""

import argparse
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time
from urllib.parse import urlencode

CORE = "/api/v1"
APPS = "/apis/apps/v1"
METRICS = "/apis/metrics.k8s.io/v1beta1"
RESOURCES = {
    "pods": (CORE, "pods"),
    "claims": (CORE, "persistentvolumeclaims"),
    "deployments": (APPS, "deployments"),
    "statefulsets": (APPS, "statefulsets"),
    "daemonsets": (APPS, "daemonsets"),
    "replicasets": (APPS, "replicasets"),
    "hpas": ("/apis/autoscaling/v2", "horizontalpodautoscalers"),
    "metrics": (METRICS, "pods"),
    "nodes": (CORE, "nodes"),
    "node_metrics": (METRICS, "nodes"),
    "trivy": ("/apis/aquasecurity.github.io/v1alpha1", "vulnerabilityreports"),
}
ORDER = ["critical", "high", "medium", "low", "info"]
MIB = 1024 ** 2


def clean(value):
    return "".join(ch if ch.isprintable() else "?" for ch in str(value))[:240]


def quantity(value):
    """Positive Kubernetes decimal, binary or exponent quantity in base units."""
    match = re.fullmatch(r'\+?(\d+(?:\.\d*)?|\.\d+)([eE][+-]?\d+|[numkMGTPE]|[KMGTPE]i)?', str(value))
    if not match:
        raise ValueError("invalid resource quantity")
    number, suffix = match.groups()
    scale = Decimal(1)
    if suffix and suffix.endswith("i"):
        scale = Decimal(1024) ** ("KMGTPE".index(suffix[0]) + 1)
    elif suffix and len(suffix) == 1:
        scale = Decimal(10) ** dict(n=-9, u=-6, m=-3, k=3, M=6, G=9, T=12, P=15, E=18)[suffix]
    elif suffix:
        exponent = int(suffix[1:])
        if abs(exponent) > 40:
            raise ValueError("quantity outside supported range")
        scale = Decimal(10) ** exponent
    result = float(Decimal(number) * scale)
    if not math.isfinite(result):
        raise ValueError("nonfinite quantity")
    return result


def units(resources):
    return (quantity(resources.get("cpu", 0)) * 1000, quantity(resources.get("memory", 0)) / MIB)


def timestamp(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("missing timezone")
    return int(stamp.timestamp())


def key(obj):
    m = obj["metadata"]
    return m.get("namespace", ""), m["name"]


def owner(obj):
    for ref in obj["metadata"].get("ownerReferences", []):
        if ref.get("controller"):
            return ref["kind"], ref["name"]
    return None


def conditions(obj):
    return {c["type"]: c for c in obj.get("status", {}).get("conditions", [])}


def collect(cli, context, namespace, resource):
    base, plural = RESOURCES[resource]
    if base == METRICS:
        try:
            return read_pages(cli, context, namespace, resource, "/apis/metrics.k8s.io/v1", plural)
        except subprocess.CalledProcessError:
            pass  # Older Metrics Server installations expose only v1beta1.
    return read_pages(cli, context, namespace, resource, base, plural)


def read_pages(cli, context, namespace, resource, base, plural):
    if namespace and resource not in ("nodes", "node_metrics"):
        base += "/namespaces/" + namespace
    path = base + "/" + plural
    params = {"limit": 200}
    items = []
    seen = set()
    for _ in range(1000):
        url = path + "?" + urlencode(params)
        proc = subprocess.run([cli, "--context=" + context, "--request-timeout=30s",
                               "get", "--raw=" + url], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              check=True, timeout=40)
        page = json.loads(proc.stdout)
        if not isinstance(page["items"], list):
            raise ValueError("invalid list")
        if base == METRICS or base == "/apis/metrics.k8s.io/v1":
            expected = "PodMetricsList" if resource == "metrics" else "NodeMetricsList"
            if page.get("kind") != expected:
                raise ValueError("unexpected metrics API response")
        if namespace and resource not in ("nodes", "node_metrics"):
            if any(key(obj)[0] != namespace for obj in page["items"]):
                raise ValueError("unexpected namespace")
        items.extend(page["items"])
        token = page.get("metadata", {}).get("continue")
        if not token:
            return items
        if token in seen:
            raise ValueError("repeated page")
        seen.add(token)
        params["continue"] = token
    raise ValueError("pagination limit reached")


def load_live(args):
    data, missing = {}, {}
    for name in RESOURCES:
        if name in ("nodes", "node_metrics") and not args.nodes:
            continue
        if name == "trivy" and not args.trivy:
            continue
        try:
            data[name] = collect(args.cli, args.context, args.namespace, name)
        except subprocess.CalledProcessError:
            missing[name] = "read failed: check authorization, context and API availability"
        except subprocess.TimeoutExpired:
            missing[name] = "timed out"
        except (ValueError, KeyError, TypeError, AttributeError):
            missing[name] = "invalid or partial response"
    return data, missing


def open_history(path):
    db = sqlite3.connect(path, timeout=5)
    db.execute("""CREATE TABLE IF NOT EXISTS samples (
        identity TEXT, bucket INTEGER, cpu REAL, mem REAL, blocked INTEGER,
        PRIMARY KEY(identity, bucket))""")
    return db


def remember(db, identity, stamp, cpu, memory, blocked):
    # A busy polling loop cannot manufacture additional five-minute intervals.
    db.execute("""INSERT INTO samples VALUES(?,?,?,?,?)
        ON CONFLICT(identity,bucket) DO UPDATE SET
        cpu=max(cpu,excluded.cpu), mem=max(mem,excluded.mem),
        blocked=max(blocked,excluded.blocked)""",
               (identity, stamp // 300, cpu, memory, int(blocked)))


def advice(db, identity, now, requests, limits):
    rows = db.execute("""SELECT cpu,mem,blocked FROM samples
        WHERE identity=? AND bucket BETWEEN ? AND ?""",
                      (identity, now // 300 - 287, now // 300)).fetchall()
    result = {"buckets": len(rows)}
    if len(rows) < 260:
        result["hold"] = "need 260 of 288 five-minute buckets"
        return result
    if any(row[2] for row in rows):
        result["hold"] = "unhealthy or autoscaled samples in window"
        return result
    cpus = sorted(row[0] for row in rows)
    p95 = cpus[math.ceil(.95 * len(cpus)) - 1]
    peak = max(row[1] for row in rows)
    result.update(cpu_p95_m=round(p95, 2), memory_peak_Mi=round(peak, 2))
    for i, (metric, target) in enumerate((
            ("cpu_m", max(10, math.ceil(p95 * 1.25 / 10) * 10)),
            ("memory_Mi", max(16, math.ceil(peak * 1.2 / 16) * 16)))):
        req, cap = requests[i], limits[i]
        if (p95, peak)[i] <= 0:
            result[metric] = "hold: no positive usage"
        elif cap and (target > cap or (cpus[-1], peak)[i] >= .9 * cap):
            result[metric] = "hold: review limit pressure and throttling first"
        elif req and req == cap:
            result[metric] = "hold: review equal request and limit / QoS"
        elif req and abs(target - req) < req * .2:
            result[metric] = "within 20% of request"
        else:
            result[metric] = {"trial_request": target}
    return result


def fresh_metrics(items, now):
    valid = {}
    rejected = 0
    for m in items:
        try:
            stamp = timestamp(m["timestamp"])
            if not 0 <= now - stamp <= 180:
                raise ValueError
            valid[key(m)] = (stamp, m)
        except (KeyError, ValueError, TypeError, AttributeError):
            rejected += 1
    return valid, rejected


def review(data, missing, now, scope, db=None):
    findings, resources, node_usage = [], [], []
    def add(level, code, target, detail, action):
        findings.append(dict(severity=level, check=code, target=clean(target),
                             evidence=clean(detail), recommendation=clean(action)))

    metrics, invalid = fresh_metrics(data.get("metrics", []), now)
    nm, invalid_nodes = fresh_metrics(data.get("node_metrics", []), now)
    coverage = dict(objects={k: len(v) for k, v in data.items()}, unavailable=missing,
                    ignored_pod_metrics=invalid, ignored_node_metrics=invalid_nodes,
                    active_containers=0, measured_containers=0,
                    trivy="not requested" if "trivy" not in data and "trivy" not in missing
                    else "unavailable" if "trivy" in missing else "existing reports only")
    coverage["nodes"] = ("not requested" if "nodes" not in data and "nodes" not in missing
                         else "unavailable" if "nodes" in missing else "requested")
    for node in data.get("nodes", []):
        name = key(node)[1]
        cond = conditions(node)
        if cond.get("Ready", {}).get("status") != "True":
            add("high", "NODE_READY", name, "Ready is false, unknown or missing",
                "Check node conditions, kubelet health and scheduling impact.")
        for flag in ("DiskPressure", "MemoryPressure", "PIDPressure", "NetworkUnavailable"):
            if cond.get(flag, {}).get("status") == "True":
                add("high", "NODE_PRESSURE", name, flag, "Review capacity and affected workloads before rescheduling.")
        if key(node) in nm:
            usage = units(nm[key(node)][1]["usage"])
            available = units(node.get("status", {}).get("allocatable", {}))
            row = dict(node=name)
            for i, unit in enumerate(("cpu", "memory")):
                if available[i]:
                    pct = round(100 * usage[i] / available[i], 1)
                    row[unit + "_percent_of_allocatable"] = pct
                    if pct >= 90:
                        add("medium", "NODE_LOAD", name, f"{unit} {pct}% of allocatable",
                            "Check sustained usage, system overhead and scheduling headroom.")
            node_usage.append(row)
    for group in ("deployments", "statefulsets", "daemonsets"):
        for obj in data.get(group, []):
            spec, status = obj["spec"], obj.get("status", {})
            target = "/".join(key(obj)) + " (" + group + ")"
            if group == "daemonsets":
                want = status.get("desiredNumberScheduled")
                ready = status.get("numberReady", 0)
            else:
                want = spec.get("replicas", 1)
                ready = status.get("readyReplicas", 0)
            if want is None or ready < want:
                add("medium", "REPLICA_GAP", target, f"ready={ready} desired={want}",
                    "Check scheduling, readiness probes, image pulls and rollout progress.")
            progressing = conditions(obj).get("Progressing", {})
            if progressing.get("reason") == "ProgressDeadlineExceeded":
                add("high", "ROLLOUT_STALLED", target, "progress deadline exceeded",
                    "Compare the new revision with the last available revision.")
    for pvc in data.get("claims", []):
        phase = pvc.get("status", {}).get("phase", "Unknown")
        if phase != "Bound":
            add("high" if phase == "Lost" else "medium", "PVC", "/".join(key(pvc)), phase,
                "Check the consumer and binding mode before investigating the provisioner.")

    targets = {(key(h)[0], h["spec"]["scaleTargetRef"]["kind"], h["spec"]["scaleTargetRef"]["name"])
               for h in data.get("hpas", [])}
    parents = {key(rs): owner(rs) for rs in data.get("replicasets", [])}
    for pod in data.get("pods", []):
        ns, name = key(pod)
        target = ns + "/" + name
        spec, status = pod["spec"], pod.get("status", {})
        phase = status.get("phase", "Unknown")
        if phase == "Succeeded":
            continue
        ready = conditions(pod).get("Ready", {}).get("status") == "True"
        if phase != "Running" or not ready:
            add("high" if phase == "Failed" else "medium", "POD_STATE", target,
                f"phase={phase} ready={ready}", "Inspect scheduling, init containers and readiness events.")
        for flag in ("hostPID", "hostIPC", "hostNetwork"):
            if spec.get(flag):
                add("medium", "HOST_NAMESPACE", target, flag,
                    "Confirm the host namespace exception is necessary for this workload.")
        if any("hostPath" in v for v in spec.get("volumes", [])):
            add("medium", "HOST_VOLUME", target, "hostPath declared",
                "Check the volume exception and prefer a managed volume where possible.")

        statuses = {c["name"]: c for k in ("containerStatuses", "initContainerStatuses", "ephemeralContainerStatuses")
                    for c in status.get(k, [])}
        stamp, measurement = metrics.get((ns, name), (0, {}))
        creation = pod["metadata"].get("creationTimestamp")
        if creation and stamp and stamp < timestamp(creation):
            stamp, measurement = 0, {}
        usage = {c["name"]: c["usage"] for c in measurement.get("containers", [])}
        direct = owner(pod)
        parent = parents.get((ns, direct[1])) if direct and direct[0] == "ReplicaSet" else None
        controller = parent or direct
        held = None
        if "hpas" not in data or (direct and direct[0] == "ReplicaSet" and parent is None):
            held = "autoscaling coverage incomplete"
        elif any((ns, *ref) in targets for ref in (direct, parent) if ref):
            held = "HPA target: check utilization denominator before changing requests"
        elif not controller or controller[0] not in ("Deployment", "StatefulSet", "DaemonSet"):
            held = "unsupported or standalone workload"
        elif not ready or phase != "Running" or pod["metadata"].get("deletionTimestamp"):
            held = "pod not stable"
        elif any(st.get("restartCount", 0) >= 3 or
                 st.get("lastState", {}).get("terminated", {}).get("reason") == "OOMKilled"
                 for st in statuses.values()):
            held = "OOM or repeated restarts in pod"
        elif spec.get("resources"):
            held = "pod-level resources"
        for section in ("containers", "initContainers", "ephemeralContainers"):
            for c in spec.get(section, []):
                cid = target + "/" + c["name"]
                sc = c.get("securityContext", {})
                podsc = spec.get("securityContext", {})
                if sc.get("privileged"):
                    add("high", "PRIVILEGED", cid, "privileged=true",
                        "Review the exception and remove unnecessary privileges.")
                if sc.get("allowPrivilegeEscalation") is True:
                    add("medium", "ESCALATION", cid, "allowPrivilegeEscalation=true",
                        "Test with allowPrivilegeEscalation disabled.")
                if sc.get("runAsUser", podsc.get("runAsUser")) == 0:
                    add("medium", "ROOT_UID", cid, "explicit UID 0",
                        "Validate a non-root image and namespace-compatible UID.")
                if sc.get("seccompProfile", podsc.get("seccompProfile", {})).get("type") == "Unconfined":
                    add("medium", "SECCOMP", cid, "Unconfined", "Test RuntimeDefault or an approved local profile.")
                st = statuses.get(c["name"], {})
                state = st.get("state", {})
                reason = state.get("waiting", {}).get("reason")
                if reason and reason not in ("ContainerCreating", "PodInitializing"):
                    add("high", "WAITING", cid, reason, "Review the image reference, configuration and last termination.")
                oom = any(x.get("terminated", {}).get("reason") == "OOMKilled"
                          for x in (state, st.get("lastState", {})))
                restarts = st.get("restartCount", 0)
                if oom:
                    add("high", "OOM", cid, "current or last termination OOMKilled",
                        "Investigate memory peaks, leaks and node pressure before reviewing the memory limit.")
                if restarts >= 3:
                    add("medium", "RESTARTS", cid, f"cumulative restarts={restarts}",
                        "Compare restart rate with pod age and recent rollouts.")
                if section != "containers" or phase == "Failed":
                    continue
                coverage["active_containers"] += 1
                res = c.get("resources", {})
                req, cap = units(res.get("requests", {})), units(res.get("limits", {}))
                row = dict(container=cid, request_m_Mi=req, limit_m_Mi=cap,
                           owner="/".join(controller) if controller else None)
                resources.append(row)
                for i, label in enumerate(("cpu", "memory")):
                    if not req[i] and not spec.get("resources"):
                        add("low", "NO_REQUEST", cid, label, "Measure representative load and review scheduling requests.")
                if not cap[1] and not spec.get("resources"):
                    add("low", "MEMORY_UNBOUNDED", cid, "no container memory limit",
                        "Check memory isolation policy and representative peaks before selecting a limit.")
                if c["name"] not in usage or not all(k in usage[c["name"]] for k in ("cpu", "memory")):
                    row["hold"] = "no fresh CPU and memory sample"
                    continue
                cpu, mem = units(usage[c["name"]])
                coverage["measured_containers"] += 1
                row.update(usage_m_Mi=[round(cpu, 3), round(mem, 3)], sample_epoch=stamp)
                if cap[1] and mem >= cap[1] * .9:
                    add("high", "MEMORY_PRESSURE", cid, f"{mem:.1f}Mi of {cap[1]:.1f}Mi",
                        "Check peak working set and OOM history. Avoid reducing the memory limit.")
                if cap[0] and cpu >= cap[0] * .9:
                    add("medium", "CPU_PRESSURE", cid, f"{cpu:.1f}m of {cap[0]:.1f}m",
                        "Check throttled periods and latency before changing CPU limits.")
                reason = held or ("OOM or repeated restarts" if oom or restarts >= 3 else None)
                if db is not None and pod["metadata"].get("uid"):
                    uid = pod["metadata"]["uid"]
                    identity = json.dumps([scope, uid, c["name"], st.get("imageID") or c["image"], req, cap])
                    remember(db, identity, stamp, cpu, mem, reason is not None)
                    if not reason:
                        row["history"] = advice(db, identity, now, req, cap)
                        if any(isinstance(v, dict) for v in row["history"].values()):
                            add("info", "REQUEST_TRIAL", cid, "see history in resource table",
                                "Compare sibling replicas and peak load, then canary and monitor latency and OOMs.")
                else:
                    reason = reason or "history disabled or no pod UID"
                if reason:
                    row["hold"] = reason
    for obj in data.get("trivy", []):
        report = obj["report"]
        target = "/".join(key(obj))
        records = report.get("vulnerabilities") or []
        summary = report.get("summary") or {}
        totals = {s: summary.get(s + "Count", 0) for s in ("critical", "high", "medium", "low", "unknown")}
        if sum(totals.values()) > len(records):
            rank = "critical" if totals["critical"] else "high" if totals["high"] else "medium"
            add(rank, "TRIVY_SUMMARY", target, f"partial records: {len(records)}, totals={totals}",
                "Review the source report and confirm image and scan age.")
        for vuln in records:
            level = str(vuln.get("severity", "unknown")).lower()
            add(level if level in ORDER else "medium", "TRIVY_REPORTED", target,
                "{} {} {} fixed={} reported={} severity={}".format(
                    vuln.get("vulnerabilityID", "?"), vuln.get("resource", "?"),
                    vuln.get("installedVersion", "?"), vuln.get("fixedVersion") or "unspecified",
                    report.get("updateTimestamp") or obj["metadata"].get("creationTimestamp", "?"), level),
                "Confirm image digest and report age. Review vendor fixes, rebuild and rescan.")
    if "trivy" in data and not data["trivy"]:
        coverage["trivy"] = "no reports found"
    coverage["measured_nodes"] = len(node_usage)
    coverage["partial"] = bool(missing or coverage["trivy"] == "no reports found"
                               or coverage["measured_containers"] < coverage["active_containers"]
                               or len(node_usage) < len(data.get("nodes", [])))
    findings.sort(key=lambda f: (ORDER.index(f["severity"]), f["target"], f["check"]))
    return dict(scope=scope, generated_at=datetime.fromtimestamp(now, timezone.utc).isoformat(),
                coverage=coverage, counts=dict(Counter(f["severity"] for f in findings)),
                findings=findings, containers=resources, nodes=node_usage)


def render(report):
    coverage = report["coverage"]
    print(f"KUBE REVIEW | {report['scope']} | {report['generated_at']}")
    print("Read-only observations. Verify before acting. No changes applied.")
    print("Objects:", " ".join(f"{k}={v}" for k, v in coverage["objects"].items()))
    for name, why in coverage["unavailable"].items():
        print(f"UNAVAILABLE {name}: {why}")
    print("Vulnerability coverage:", coverage["trivy"], "(no active scan)")
    print("Fresh container metrics: {measured_containers}/{active_containers}".format(**coverage))
    print("Node checks:", coverage["nodes"], "| measured:", coverage["measured_nodes"])
    if coverage["partial"]:
        print("PARTIAL: one or more requested sources or measurements are missing.")
    print("Findings:", json.dumps(report["counts"]))
    for f in report["findings"]:
        print("[{severity}] {check} {target} | {evidence}\n  {recommendation}".format(**f))
    for node in report["nodes"]:
        print("NODE", json.dumps(node))
    print("CONTAINERS | CPU in m, memory in Mi | 0 request/limit means unset or zero")
    for row in report["containers"]:
        print(json.dumps(row, sort_keys=True))
    print("Trial requests are per-container hypotheses. Check replicas, HPA/VPA, QoS and SLOs.")


def demo():
    data = {k: [] for k in RESOURCES}
    now = 1767225600
    meta = {"namespace": "sample", "name": "api-0", "uid": "synthetic-pod",
            "ownerReferences": [{"controller": True, "kind": "StatefulSet", "name": "api"}]}
    data["pods"] = [{"metadata": meta, "spec": {"containers": [{
        "name": "api", "image": "example.invalid/api:demo",
        "securityContext": {"allowPrivilegeEscalation": True},
        "resources": {"requests": {"cpu": "800m", "memory": "512Mi"},
                      "limits": {"cpu": "2", "memory": "1Gi"}}}]},
        "status": {"phase": "Running", "conditions": [{"type": "Ready", "status": "True"}]}}]
    data["metrics"] = [{"metadata": meta, "timestamp": "2026-01-01T00:00:00Z",
                        "containers": [{"name": "api", "usage": {"cpu": "200m", "memory": "300Mi"}}]}]
    data["statefulsets"] = [{"metadata": {"namespace": "sample", "name": "api"},
                             "spec": {"replicas": 1}, "status": {"readyReplicas": 1}}]
    data["claims"] = [{"metadata": {"namespace": "sample", "name": "data"}, "status": {"phase": "Pending"}}]
    data["trivy"] = [{"metadata": {"namespace": "sample", "name": "synthetic-report"},
                      "report": {"vulnerabilities": [{"vulnerabilityID": "DEMO-ONLY",
                                  "resource": "sample-package", "severity": "HIGH",
                                  "installedVersion": "1.0", "fixedVersion": "1.1"}]}}]
    return data, now


def simulate():
    data, now = demo()
    db = open_history(":memory:")
    try:
        # Seed the same collection path with synthetic measurements only.
        for n in reversed(range(288)):
            stamp = now - n * 300
            data["metrics"][0]["timestamp"] = datetime.fromtimestamp(stamp, timezone.utc).isoformat()
            result = review(data, {}, stamp, "DEMO / synthetic data", db)
        return result
    finally:
        db.close()


def run(args, db):
    if args.demo:
        return simulate()
    data, missing = load_live(args)
    now = int(time.time())
    scope = args.context + "/" + (args.namespace or "*")
    if db is None:
        return review(data, missing, now, scope)
    with db:
        db.execute("DELETE FROM samples WHERE bucket < ?", (now // 300 - 287,))
        return review(data, missing, now, scope, db)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("-n", "--namespace", help="review this namespace")
    scope.add_argument("--all-namespaces", action="store_true", help="explicit cluster-wide workload scope")
    scope.add_argument("--demo", action="store_true", help="offline simulation, no CLI or kubeconfig")
    parser.add_argument("--context", help="explicit trusted kubeconfig context for live reads")
    parser.add_argument("--cli", choices=("kubectl", "oc"), default="kubectl")
    parser.add_argument("--nodes", action="store_true", help="also read cluster-wide nodes and node metrics")
    parser.add_argument("--trivy", action="store_true", help="include existing Trivy Operator reports")
    parser.add_argument("--history", type=Path, help="local SQLite file for 24h request estimates")
    parser.add_argument("--interval", type=int, help="repeat every N seconds (minimum 60)")
    parser.add_argument("--json", action="store_true", help="one JSON object per run")
    args = parser.parse_args()
    if args.demo and (args.context or args.nodes or args.trivy or args.history or args.interval is not None):
        parser.error("--demo cannot be combined with live or history options")
    if not args.demo and (not args.context or not args.context.isprintable()):
        parser.error("live reads require --context NAME")
    if args.namespace is not None and not re.fullmatch(r"[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?", args.namespace):
        parser.error("invalid namespace")
    if args.interval is not None and args.interval < 60:
        parser.error("--interval must be at least 60 seconds")
    previous_mask = os.umask(0o077)
    db = None
    try:
        if args.history:
            db = open_history(args.history)
        while True:
            start = time.monotonic()
            report = run(args, db)
            if args.json:
                print(json.dumps(report, allow_nan=False, sort_keys=True))
            else:
                render(report)
            sys.stdout.flush()
            if args.interval is None:
                if report["coverage"]["partial"]:
                    return 2
                return int(any(f["severity"] in ("critical", "high") for f in report["findings"]))
            time.sleep(max(1, args.interval - (time.monotonic() - start)))
    except KeyboardInterrupt:
        return 130
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, AttributeError, ArithmeticError) as err:
        print(f"Review failed ({type(err).__name__}). Check CLI, API response and history path.", file=sys.stderr)
        return 2
    finally:
        os.umask(previous_mask)
        if db is not None:
            db.close()


if __name__ == "__main__":
    sys.exit(main())
