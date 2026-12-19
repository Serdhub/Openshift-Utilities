# Service selectors behind an admitted route

Independent practice exercise · Based on public objectives · 19 December 2026

## Study alignment

[EX280](https://www.redhat.com/en/services/training/red-hat-certified-openshift-administrator-exam) covers configuring Services and matching labels to
selectors. [DO180](https://www.redhat.com/en/services/training/red-hat-openshift-administration-i-operating-a-production-cluster) covers diagnosing application connectivity.
In this exercise the route is already admitted. The task tests Service
configuration, not route creation. The HTTP status alone cannot identify
the cause.

[Red Hat reference · Service API in OpenShift 4.22](https://docs.redhat.com/en/documentation/openshift_container_platform/4.22/html/network_apis/service-v1)

## Task

A route named `shop` is admitted by the intended router. Its target is the
Service `shop`, port `http`. Two ready pods carry `app=store,tier=web`,
and both listen on TCP 8080. No other pods exist in the project.

```yaml
apiVersion: v1
kind: Service
metadata:
  name: shop
spec:
  selector:
    app: shop
    tier: web
  ports:
    - name: http
      port: 80
      targetPort: 8080
```

Identify the single field that needs changing. Write the smallest correction
and decide what evidence would confirm it. Do not change the route or pods.

**Practice tip** Draw three separate links on paper. Follow the route target,
the Service selector and the backend port independently.

<details>
<summary>Solution and checks</summary>

The selector requires both labels. No pod has `app=shop`. Change only
`spec.selector.app` to `store`. On an equivalent lab setup, inspect the path
with these read-only commands.

```bash
oc -n study get route shop -o yaml
oc -n study get svc shop -o yaml
oc -n study get pods -l app=store,tier=web --show-labels
oc -n study get endpointslices.discovery.k8s.io -l kubernetes.io/service-name=shop -o yaml
```

Preview the correction in that lab if permitted. This dry run does not
persist the patch or trigger a new EndpointSlice.

```bash
oc -n study patch svc shop --type=merge --dry-run=server -o yaml \
  -p '{"spec":{"selector":{"app":"store"}}}'
```

**Self-check** The preview selects both `app=store` and
`tier=web`. It retains port 80 and target port 8080. After an
actual correction in a lab, the slices should cover both ready pods and the
expected port. Verify the application response too. Admission alone says
nothing about backend health.

**Try again** If both backends are ready but listen on 8081, inspect
`spec.ports[].targetPort` before changing labels.

</details>

[EndpointSlices](https://kubernetes.io/docs/concepts/services-networking/endpoint-slices/) · [Back to the toolkit](../README.md)
