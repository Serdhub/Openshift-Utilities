# EX280 practice · Budget for a rolling update

**Target time** 6 minutes · **Skill** Project quotas · **Mode** Paper or lab dry run

A dedicated project has a four-replica Deployment. Each pod requests 250m CPU
and 256Mi memory. During an update allow one surge pod. Assume no other
workloads, no init containers or pod overhead, and no overlapping terminating
pods. The regular containers in each pod declare both requests.

Write a project quota named `rollout-budget` for exactly that peak pod count
and those aggregate CPU and memory requests. Determine whether a sixth
identical pod would fit.

**Exam habit** Write down the units and whether the task concerns requests,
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

**Pass criteria** The response shows the correct project and all three hard
limits under `spec.hard`. A sixth pod would require 1500m CPU and 1536Mi.
The dry run validates the quota object only. It does not test enforcement.
In a real rollout, terminating pods and other workloads may need extra headroom.

**Try again** With two surge pods, the peak becomes six and the sixth fits.

</details>

[Resource quotas](https://kubernetes.io/docs/concepts/policy/resource-quotas/) · [Back to the toolkit](../README.md)
