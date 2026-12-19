# VM restart behavior after a clean shutdown

Independent practice exercise · Based on public objectives · 19 December 2026

## Study alignment

[EX316](https://www.redhat.com/en/services/training/red-hat-certified-specialist-openshift-virtualization-ex316) includes changing VM run strategies under the health
probe objectives. [DO156](https://www.redhat.com/en/services/training/do156-red-hat-openshift-virtualization-administration-i-operating-virtual-machines) covers VM operations and
[DO256](https://www.redhat.com/en/services/training/do256-red-hat-openshift-virtualization-administration-ii-configuring-production-virtual-machines) covers resilience. This task focuses on VM lifecycle
policy. A run strategy alone does not provide high availability.

[Red Hat reference · VM run strategies in OpenShift 4.18, section 13.1.2](https://docs.redhat.com/en/documentation/openshift_container_platform/4.18/html/virtualization/nodes)

## Task

A training VM named `ledger` currently uses `spec.running: true`. The new
requirement is to restart after a qualifying failure but remain stopped
after a clean guest shutdown. Select a run strategy and prepare a single
merge patch. Assume the VM is managed directly, outside GitOps.

**Practice tip** Distinguish the persistent VM definition from its running
instance (VMI). Check which object owns the setting before editing.

<details>
<summary>Solution and checks</summary>

Use `RerunOnFailure`. Remove the legacy `running` field in the same patch.
The two fields are mutually exclusive. In an OpenShift Virtualization lab
with the matching VM and patch permission, preview the change.

```bash
oc -n study get vm ledger -o yaml
oc -n study patch vm ledger --type=merge --dry-run=server -o yaml \
  -p '{"spec":{"running":null,"runStrategy":"RerunOnFailure"}}'
```

**Self-check** The returned VM spec includes `runStrategy: RerunOnFailure`
and omits `running`. The preview does not restart the VM or change the
stored object. Applying this strategy can start a stopped VM. A clean guest shutdown
should leave the VM stopped, while a failed VMI should be recreated. Test runtime
behavior only on a disposable guest. A guest OS crash is not necessarily
reported as a failed VMI.

**Try again** If the requirement changes to operator-controlled starts and
stops, explain why `Manual` would be a better fit.

</details>

[Back to the toolkit](../README.md)
