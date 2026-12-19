# EX316 practice · A VM that stays off after shutdown

**Target time** 7 minutes · **Skill** VM lifecycle · **Mode** Offline or lab dry run

A training VM named `ledger` currently uses `spec.running: true`. The new
requirement is to restart after a qualifying failure but remain stopped
after a clean guest shutdown. Select a run strategy and prepare a single
merge patch. Assume the VM is managed directly, outside GitOps.

**Exam habit** Distinguish the persistent VM definition from its running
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

**Pass criteria** The returned VM spec includes `runStrategy: RerunOnFailure`
and omits `running`. The preview does not restart the VM or change the
stored object. Applying this strategy can start a stopped VM. Test runtime
behavior only on a disposable guest. A guest OS crash is not necessarily
reported as a failed VMI.

**Try again** If the requirement changes to operator-controlled starts and
stops, explain why `Manual` would be a better fit.

</details>

[Red Hat VM run strategies](https://docs.redhat.com/en/documentation/openshift_container_platform/4.20/html/virtualization/nodes) · [Back to the toolkit](../README.md)
