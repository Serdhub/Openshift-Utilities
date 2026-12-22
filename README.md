# OpenShift Utilities

Six read-only checks for OpenShift 4 and four free practice exercises.
Run the examples on a laptop with Python 3.9+ and no third-party packages.
Live checks also need an authenticated `oc` client and permission to list
the requested resource.

## Kube Review · read-only Kubernetes agent

[Agent guide](agent/README.md) · [Python source](agent/kube_review.py) · [Optional access roles](agent/rbac.yaml)

Review workload health, security settings and resource usage. Include existing
Trivy Operator findings on request. Collect local metrics history for trial
CPU and memory requests. Python 3.10+ and no third-party packages.

```bash
python3 agent/kube_review.py --demo
```

The offline demo intentionally returns 1 for a synthetic high-severity finding.
The agent has no write or remediation mode.

## Start with a saved example

```bash
git clone https://github.com/Serdhub/Openshift-Utilities.git
cd Openshift-Utilities
python3 oc_checks.py pods --file examples/pods.json
```

```text
REVIEW demo/api  Ready=False; api: CrashLoopBackOff, restarts=5, last=OOMKilled
pods: 2 checked, 1 to review
```

The sample deliberately returns **1**. It contains one healthy pod and one
that needs review. The previous termination reason is a clue, not proof of
the current failure. Compare memory usage with limits and recent releases.

## Six checks

Each command in [oc_checks.py](oc_checks.py) accepts the corresponding
synthetic JSON file. For example, try `python3 oc_checks.py pools --file examples/pools.json`.

| Command after `python3 oc_checks.py` | What it highlights | Sample |
| --- | --- | --- |
| `operators` | Missing or unexpected Available, Degraded and Progressing conditions | [JSON](examples/operators.json) |
| `pools` | Paused or updating machine config pools, degraded nodes and mismatched counts | [JSON](examples/pools.json) |
| `pods -n demo` | Readiness, failed init containers, waiting reasons and three or more restarts per container | [JSON](examples/pods.json) |
| `rollouts -n demo` | Deployment generations, replica counts, pauses and progress failures | [JSON](examples/rollouts.json) |
| `claims -n demo` | Unbound, terminating or resizing persistent volume claims | [JSON](examples/claims.json) |
| `routes -n demo` | Missing ingress status and admission problems per router | [JSON](examples/routes.json) |

### Live use

Confirm the target first. Replace `demo` with a project you can read.

```bash
oc whoami --show-server
oc auth can-i list pods -n demo
python3 oc_checks.py pods -n demo
```

The first two checks are cluster-wide. The other four require an explicit
project. Each live check runs one `oc get` command with a 20-second request
timeout and a 60-second process timeout. No admin shell or write access
is needed. Treat report output as internal operational data.

### Offline use and automation

Pass a complete JSON list from `oc get RESOURCE -o json` using `--file PATH`
or `--file -` for standard input. Omit `-n` in offline mode. The report
covers the entire input. Use the synthetic examples for sharing. Real
exports can contain environment values, private keys or other sensitive
data and should stay out of Git.

| Exit | Meaning |
| --- | --- |
| 0 | No findings in the supplied objects. Check the count because the list can be empty. |
| 1 | At least one finding. An expected rollout, pause or delayed storage binding can trigger this. |
| 2 | Invalid input, missing permissions, timeout or command failure. |

A check is a point-in-time observation. Route admission does not test HTTP.
Pod restart counts are cumulative for the current pod, with no time window.
Completed pods are skipped. Rollouts cover Deployments only.

## Four independent study exercises

These are original community exercises. Red Hat publishes the objectives and
course outlines linked below. The scenarios, sample data, solutions and
self-checks were written for this repository. They are not official Red Hat
labs, exam questions or scoring criteria. They cover selected skills only.

| Exercise | Related Red Hat coursework | Public objective practiced |
| --- | --- | --- |
| [Project quota](practice/project-quota.md) | [DO280](https://www.redhat.com/en/services/training/red-hat-openshift-administration-ii-configuring-a-production-cluster) | [EX280](https://www.redhat.com/en/services/training/red-hat-certified-openshift-administrator-exam) · Set a project quota |
| [Route and Service](practice/route-service.md) | [DO180](https://www.redhat.com/en/services/training/red-hat-openshift-administration-i-operating-a-production-cluster) | [EX280](https://www.redhat.com/en/services/training/red-hat-certified-openshift-administrator-exam) · Configure a Service using labels and selectors |
| [Persistent volume claim](practice/storage-binding.md) | [DO180](https://www.redhat.com/en/services/training/red-hat-openshift-administration-i-operating-a-production-cluster) | [EX180](https://www.redhat.com/en/services/training/ex180-red-hat-certified-technologist-in-openshift-exam) · Request persistent storage for an application |
| [VM lifecycle](practice/vm-lifecycle.md) | [DO156](https://www.redhat.com/en/services/training/do156-red-hat-openshift-virtualization-administration-i-operating-virtual-machines) and [DO256](https://www.redhat.com/en/services/training/do256-red-hat-openshift-virtualization-administration-ii-configuring-production-virtual-machines) | [EX316](https://www.redhat.com/en/services/training/red-hat-certified-specialist-openshift-virtualization-ex316) · Update a VM run strategy |

**How to use the map.** EX280 also expects the skills of a Red Hat Certified
Technologist in OpenShift. The storage exercise builds that foundation.
Delayed binding is an extra troubleshooting example, not a separately listed
EX280 objective. The VM exercise focuses on one part of EX316. It does not
cover the entire virtualization curriculum.

**Version check.** Reviewed on 19 December 2026 against the linked English
exam pages for OpenShift 4.22 (EX180 and EX280) and 4.18 (EX316). Check
the objectives for the version you book. Course and exam releases can differ.

Try the tasks before expanding the solutions. The optional CLI previews
require an authorized lab with the described resources and permissions.
A server dry run checks admission without saving the change. It cannot
demonstrate runtime behavior. The Python examples are optional study aids.

## Test locally

```bash
python3 -m unittest discover -s tests -v
```

Tests use synthetic lists and a mocked `oc` process. No cluster connection
is made.

## Legacy etcd script

[etcd_consistency_keys_check.sh](etcd_consistency_keys_check.sh) is the
original control-plane script, separate from the six checks. It enumerates
keys and reads each one individually. It can generate substantial load and
expose key names. It cannot establish database consistency or reliably
detect empty values. Review it before considering any use.

Independent community material. No affiliation with the Red Hat exam program.

---

Need structured AI prompts for incident troubleshooting? → [DevOps AI Prompt Pack](https://serdhub.gumroad.com/l/devops-ai-prompt-pack) (free sample included)
