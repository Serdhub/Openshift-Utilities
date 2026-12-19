# Project quota for a rolling update

Independent practice exercise · Based on public objectives · 19 December 2026

## Study alignment

[EX280](https://www.redhat.com/en/services/training/red-hat-certified-openshift-administrator-exam) covers project quotas in the developer self-service
objectives. [DO280](https://www.redhat.com/en/services/training/red-hat-openshift-administration-ii-configuring-a-production-cluster) covers resource quotas for shared clusters.
The surge count and resource requests below are practice inputs.

[Red Hat reference · Quotas in OpenShift 4.22](https://docs.redhat.com/en/documentation/openshift_container_platform/4.22/html/building_applications/quotas)

## Task

A dedicated project has a four-replica Deployment. Each pod requests 250m CPU
and 256Mi memory. During an update allow one surge pod. Assume no other
workloads, no init containers or pod overhead, and no overlapping terminating
pods. The regular containers in each pod declare both requests.

Write a project quota named `rollout-budget` for exactly that peak pod count
and those aggregate CPU and memory requests. Determine whether a sixth
identical pod would fit.

**Practice tip** Write down the units and whether the task concerns requests,
limits or object counts before generating YAML.

<details>
<summary>Solution and checks</summary>

Five pods require 1250m CPU and 1280Mi memory. Save as `budget.yaml`.

```yaml
apiVersion: v1
kind: ResourceQuota
metadata:
  name: rollout-budget
spec:
  hard:
    pods: "5"
    requests.cpu: "1250m"
    requests.memory: 1280Mi
```

With a dedicated practice project and permission to create quotas, validate
the manifest without persisting it. Replace `study` with the lab project.

```bash
oc create --dry-run=server -n study -f budget.yaml -o yaml
```

**Self-check** The response shows the correct project and all three hard
limits under `spec.hard`. A sixth pod would require 1500m CPU and 1536Mi.
The dry run validates the quota object only. It does not test enforcement.
In a real rollout, terminating pods and other workloads may need extra headroom.

**Try again** Set the desired surge to two. The original quota still blocks
a sixth simultaneous pod. To allow six, increase all three hard limits to
six pods, 1500m CPU and 1536Mi memory. Raising the pod count alone leaves
both resource budgets exhausted.

</details>

[Resource quotas](https://kubernetes.io/docs/concepts/policy/resource-quotas/) · [Back to the toolkit](../README.md)
