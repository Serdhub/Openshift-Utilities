# EX280 practice · The pending volume

**Target time** 5 minutes · **Skill** Storage and scheduling · **Mode** Offline

From the repository root run the saved example.

```bash
python3 oc_checks.py claims --file examples/claims.json
```

The exercise adds two facts. The `zonal` class uses `WaitForFirstConsumer`,
and no pod references the pending claim. Explain why the output warrants a
review. Which evidence would justify investigating the storage driver?

**Exam habit** Check the class and the first consumer before recreating
anything. The claim may be waiting for a scheduling decision.

<details>
<summary>Solution and checks</summary>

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

**Pass criteria** Explain the difference between a waiting claim, an
unschedulable consumer and repeated provisioning errors. For a consumer,
inspect its scheduling events. Repeated `ProvisioningFailed` events with
driver errors warrant a storage investigation. Avoid forcing `spec.nodeName`
on the pod because it bypasses normal scheduling.

**Try again** For an `Immediate` class, lack of a consumer does not explain
the delay. Check events, available matching volumes and provisioning.

</details>

[Volume binding modes](https://kubernetes.io/docs/concepts/storage/storage-classes/#volume-binding-mode) · [Back to the toolkit](../README.md)
