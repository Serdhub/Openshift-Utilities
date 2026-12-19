# Kube Review

A local, read-only advisor for Kubernetes and OpenShift. Run a one-time
review or collect periodic resource measurements. All analysis runs locally
using Python's standard library. The agent has no remediation mode.

## Quick start

From the repository root, with Python 3.10 or later:

```bash
python3 agent/kube_review.py --demo
```

The demo uses an in-memory database, synthetic measurements and a fictional
scanner finding. It intentionally returns **1**. It does not open a kubeconfig.

For a live review use an installed, authenticated `kubectl` or `oc` and an
explicit **trusted** context. Replace the context and namespace below.
Start with one application namespace.

```bash
python3 agent/kube_review.py --context my-lab -n shop
python3 agent/kube_review.py --cli oc --context my-lab -n shop --json
```

For an authorized cluster-wide review, including node conditions and
existing vulnerability reports from Trivy Operator:

```bash
python3 agent/kube_review.py --context my-lab --all-namespaces --nodes --trivy
```

Omit `--trivy` if the operator is not installed. Omit `--nodes` to skip
cluster-scoped reads. Combining `-n` with `--nodes` still reviews **all**
nodes. Set a suitable memory budget for large clusters. Each collection is
paged where supported, then held in memory. Start with one project before
enabling full-cluster collection.

## Interpreting a report

| Area | Evidence and limits |
| --- | --- |
| Availability | Pod phase and readiness, waiting containers, OOM kills, three or more cumulative restarts, replica gaps, rollout deadlines and unbound PVCs. A pending claim may be normal before scheduling. |
| Node health | With `--nodes`, readiness, pressure conditions, network status and current CPU and memory relative to allocatable. System processes can contribute to usage. |
| Security settings | Explicit privilege escalation, privileged containers, UID 0, unconfined seccomp, host namespaces and hostPath. Includes init and ephemeral containers. Review platform exceptions. This is a subset of the Pod Security Standards. |
| Reported vulnerabilities | With `--trivy`, existing namespaced VulnerabilityReport records, severity, package, installed and fixed versions when supplied. Rows refer to the report object. Check its age, image digest, vendor advisory and current workload before taking action. |
| Resources | Regular application containers, with requests, limits and fresh CPU and memory measurements when available. Arrays ending in `_m_Mi` are ordered as CPU millicores and memory MiB. Zero for a request or limit means unset or zero. |

No active scanning, registry access or software version matching takes place.
No report is proof that an image is safe. Report counts can include repeated
packages, old workloads and multiple reports for the same image. Absence of
reports with `--trivy` marks the run partial. A non-empty list does not imply
coverage of every running image.

One-shot exit codes:

| Code | Meaning |
| --- | --- |
| 0 | All requested reads completed without high or critical findings or detected metric gaps. Check lower-severity findings and object counts too. |
| 1 | At least one high or critical finding. The demo deliberately exercises this path. |
| 2 | Partial coverage or a run failure. This takes precedence over 1. Check `coverage.unavailable`, `coverage.partial` and findings together. |

Use `--json` for one JSON object per run. A fatal input, CLI or database
error can instead produce only a diagnostic on stderr. In periodic mode,
inspect every record for partial coverage. Stop with Ctrl+C.

## Request tuning

For continuous local sampling, keep the history outside the repository in a
private directory. The command below polls every five minutes and writes
newline-delimited JSON. Rotate the report file if keeping the process running.

```bash
umask 077
mkdir -p "$HOME/.local/state/kube-review"
python3 agent/kube_review.py --cli oc --context my-lab -n shop \
  --history "$HOME/.local/state/kube-review/shop.db" --interval 300 --json \
  >> "$HOME/.local/state/kube-review/shop.jsonl"
```

The database is optional. Reusing the same file with one-shot calls also
works. Without history, a point above 90% of a CPU or memory limit prompts
a review. It does not generate a numeric request. Missing requests and
missing memory limits are flagged separately.

**How estimates work**

1. Accept metrics up to 180 seconds old. Discard future samples and pod
   metrics older than the pod. Use one series per context, scope, pod UID,
   container, image identity, requests and limits. Pod replacement starts
   a new series.
2. Keep the highest observed CPU and memory reading in each five-minute
   bucket. Retain the latest 288 buckets, pruning older rows on the next
   successful history run. Require at least 260 distinct buckets. This is
   sampled usage, not continuous peak telemetry.
3. For eligible containers, trial CPU is 1.25 times the nearest-rank p95
   of bucket CPU maxima, rounded up to 10m. Trial memory is 1.20 times
   the maximum sampled working set, rounded up to 16Mi. Minimums are
   10m and 16Mi. Changes below 20% of a positive request are suppressed.
4. Hold estimates for HPA targets, unresolved ReplicaSet owners, missing HPA
   coverage, unstable pods, unsupported controllers or pod-level resources.
   Only Deployments, StatefulSets and DaemonSets qualify. A recorded hold
   blocks the series for the rest of the window. Individual resources are
   held when usage is zero, the proposed request exceeds a limit, samples
   approach the limit or a positive request equals its limit.

**Example from the demo.** A p95 of 200m and a memory peak of 300Mi yield
trial requests of 250m and 368Mi. These are configurable workload decisions,
not universal defaults. The multipliers, thresholds and sampling policy are
project heuristics. No vendor prescribes these values.

Validate candidates across replicas, release cycles, load spikes, throttling,
latency objectives, memory limits, quotas, QoS and scheduling capacity.
Check VPA, custom autoscalers and policy controllers separately. A short
window can miss weekly peaks. Test any changes independently on a canary
with a rollback plan. The agent never patches a workload or proposes new
hard limits.

## Access and data handling

[rbac.yaml](rbac.yaml) contains three **unbound** example ClusterRoles.
A cluster administrator can bind the workload role to a dedicated identity
with a RoleBinding in one namespace. Grant the Trivy role separately in
that namespace if needed. Cluster-wide collection requires corresponding
cluster-wide permissions. The node role is only needed for `--nodes`.
The agent never creates roles, bindings or credentials.

The live transport issues only fixed `get --raw` collection requests. Kubernetes
authorizes these as `list`. It tries Metrics API v1 and falls back to v1beta1
on CLI failure. CLI stderr is suppressed to avoid echoing sensitive details.
Use the same identity and context to check a failed data source separately.

The agent never requests Secrets, ConfigMaps, pod logs, shell access, proxies
or remote commands. Pod and workload definitions can themselves contain
sensitive data. They are processed in memory. There is no raw object dump.
Reports include operational identifiers and selected status fields. The
database stores series identifiers, including image references, and usage.
Protect both. Use a private path, a trusted CLI and kubeconfig, including
any credential plugins. A read-only identity is a separate safeguard from
the read-only command set.

## Verification and references

```bash
python3 -m unittest discover -s tests -p test_kube_review.py -v
```

[Tests](../tests/test_kube_review.py) use fixtures and a simulated CLI.
They do not require a cluster. Validate against your own API versions and
RBAC in a lab before using the results for operational decisions.

- [Kubernetes RBAC](https://kubernetes.io/docs/reference/access-authn-authz/rbac/)
- [Resource metrics pipeline](https://kubernetes.io/docs/tasks/debug/debug-cluster/resource-metrics-pipeline/)
- [Kubernetes resource requests and limits](https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/)
- [Horizontal Pod Autoscaling](https://kubernetes.io/docs/concepts/workloads/autoscaling/horizontal-pod-autoscale/)
- [Pod Security Standards](https://kubernetes.io/docs/concepts/security/pod-security-standards/)
- [Trivy Operator VulnerabilityReport](https://aquasecurity.github.io/trivy-operator/latest/docs/crds/vulnerability-report/)
