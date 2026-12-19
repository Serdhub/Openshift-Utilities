# Request persistent storage and interpret a pending claim

Independent practice exercise · Based on public objectives · 19 December 2026

## Study alignment

[EX180](https://www.redhat.com/en/services/training/ex180-red-hat-certified-technologist-in-openshift-exam) includes provisioning persistent storage.
[DO180](https://www.redhat.com/en/services/training/red-hat-openshift-administration-i-operating-a-production-cluster) covers attaching storage to workloads.
[EX280](https://www.redhat.com/en/services/training/red-hat-certified-openshift-administrator-exam) assumes Technologist-level skills. The second part
extends the exercise with a scheduling example. Red Hat does not list
this particular binding scenario as a separate exam task.

[Red Hat reference · PersistentVolumeClaim API in OpenShift 4.22](https://docs.redhat.com/en/documentation/openshift_container_platform/4.22/html/storage_apis/persistentvolumeclaim-v1)

## Task

### Request storage

In a disposable project named `demo`, assume a working StorageClass named
`zonal` that supports dynamic provisioning. Write a claim named `cache` for
2Gi with `ReadWriteOnce` access. Show how a pre-existing Deployment named
`api` could mount that claim at `/var/cache/app` in its `api` container.
Assume the Deployment and claim belong to the same project.

### Interpret the delayed binding example

Consider a separate snapshot where `demo/cache` is Pending and `demo/data`
is Bound. Optionally reproduce the report from the repository root. The
fixture is a reduced status snapshot, not an installable manifest.

```bash
python3 oc_checks.py claims --file examples/claims.json
```

The exercise adds two facts. The `zonal` class uses `WaitForFirstConsumer`,
and no pod references the pending claim. Explain why the output warrants a
review. Which evidence would justify investigating the storage driver?

**Practice tip** Check the class and the first consumer before recreating
anything. The claim may be waiting for a scheduling decision.

<details>
<summary>Solution and checks</summary>

Save the claim as `cache.yaml`.

```yaml
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: cache
spec:
  storageClassName: zonal
  accessModes:
    - ReadWriteOnce
  resources:
    requests:
      storage: 2Gi
```

Save the following **strategic merge patch** as `mount.yaml`. The two
volume names must match, and `claimName` must match the PVC name.

```yaml
spec:
  template:
    spec:
      containers:
        - name: api
          volumeMounts:
            - name: app-cache
              mountPath: /var/cache/app
      volumes:
        - name: app-cache
          persistentVolumeClaim:
            claimName: cache
```

For an optional preview, use a lab with the existing Deployment and no
claim named `cache`. Verify storage size, access mode, class, volume and
mount path in the responses. These previews are independent. They do
not provision a volume or start a pod.

```bash
oc -n demo create --dry-run=server -f cache.yaml -o yaml
oc -n demo patch deployment api --type=strategic --patch-file=mount.yaml --dry-run=server -o yaml
```

In a provisioned lab, check for a Bound claim, a ready consumer and the
expected mount in the running pod. The separate snapshot deliberately
shows the state before any consumer exists.

The report should identify only `demo/cache` and return exit code 1. Its
phase is Pending. Delayed binding allows the scheduler to consider topology
when assigning a pod. With no consumer, the observation is expected here.

On an equivalent lab, compare the events, binding mode and pod references.
Reading the StorageClass may require additional permission.

```bash
oc -n demo describe pvc cache
oc get storageclass zonal -o jsonpath='{.volumeBindingMode}{"\n"}'
oc -n demo get pods -o custom-columns='POD:.metadata.name,CLAIMS:.spec.volumes[*].persistentVolumeClaim.claimName'
```

**Self-check** Explain the difference between a waiting claim, an
unschedulable consumer and repeated provisioning errors. For a consumer,
inspect its scheduling events. Repeated `ProvisioningFailed` events with
driver errors warrant a storage investigation. Avoid forcing `spec.nodeName`
on the pod because it bypasses normal scheduling.

**Try again** For an `Immediate` class, lack of a consumer does not explain
the delay. Check events, available matching volumes and provisioning.

</details>

[Volume binding modes](https://kubernetes.io/docs/concepts/storage/storage-classes/#volume-binding-mode) · [Back to the toolkit](../README.md)
