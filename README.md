# OpenShift Utilities

Six read-only checks for OpenShift 4 and four free practice exercises.
Run the examples on a laptop with Python 3.9+ and no third-party packages.
Live checks also need an authenticated `oc` client and permission to list
the requested resource.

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

## Four exam practice exercises

Try each scenario before opening its solution. The tasks are original
practice material for self-study. Use a disposable lab for optional CLI
steps. No private exam questions or special exam-environment tools are
required. Review the current [EX280](https://www.redhat.com/en/services/training/red-hat-certified-openshift-administrator-exam)
and [EX316](https://www.redhat.com/en/services/training/red-hat-certified-specialist-openshift-virtualization-ex316)
objectives before scheduling an exam.

| Track | Exercise | Practice goal |
| --- | --- | --- |
| EX280 | [Budget for a rolling update](practice/project-quota.md) | Size CPU, memory and pod quotas for a surge |
| EX280 | [An admitted route returns 503](practice/route-service.md) | Trace a Service selector mismatch |
| EX280 | [The pending volume](practice/storage-binding.md) | Distinguish delayed binding from a provisioning error |
| EX316 | [VM shutdown behavior](practice/vm-lifecycle.md) | Choose a run strategy and validate a patch |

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
