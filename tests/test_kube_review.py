"""Offline behavior and transport contract for the Kubernetes review agent."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from agent import kube_review as kr


def cli(*args):
    out, err = io.StringIO(), io.StringIO()
    with patch.object(sys, "argv", ["agent", *args]), redirect_stdout(out), redirect_stderr(err):
        try:
            code = kr.main()
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


class Review(unittest.TestCase):
    def setUp(self):
        self.data, self.now = kr.demo()
        self.pod = self.data["pods"][0]
        self.db = kr.open_history(":memory:")
        self.addCleanup(self.db.close)

    def report(self):
        return kr.review(self.data, {}, self.now, "test", self.db)

    def checks(self):
        return {f["check"] for f in self.report()["findings"]}

    def test_quantity(self):
        for raw, value in [("512Mi", 512 * kr.MIB), ("2Gi", 2048 * kr.MIB),
                           ("400m", .4), ("1e3", 1000), ("1G", 1e9),
                           ("500000n", .0005), ("1u", .000001), (".1", .1)]:
            self.assertAlmostEqual(kr.quantity(raw), value)
        for raw in ("8GB", "-8", "Inf", "NaN", "1e999"):
            with self.assertRaises(ValueError):
                kr.quantity(raw)

    def test_demo_is_offline_and_trial_is_deterministic(self):
        with patch.object(subprocess, "run") as run:
            code, out, _ = cli("--demo", "--json")
            run.assert_not_called()
        self.assertEqual(code, 1)
        history = json.loads(out)["containers"][0]["history"]
        self.assertEqual(history["cpu_m"]["trial_request"], 250)
        self.assertEqual(history["memory_Mi"]["trial_request"], 368)

    def test_no_tuning_for_single_or_repeated_sample(self):
        for _ in range(300):
            result = self.report()
        self.assertEqual(result["containers"][0]["history"]["buckets"], 1)
        self.assertNotIn("trial_request", json.dumps(result))

    def test_limit_and_qos(self):
        for i in range(260):
            kr.remember(self.db, "key", self.now - 300*i, 150, 490, False)
        result = kr.advice(self.db, "key", self.now, (800, 384), (800, 512))
        self.assertIn("equal request", result["cpu_m"])
        self.assertIn("pressure", result["memory_Mi"])
        kr.remember(self.db, "key", self.now, 150, 300, True)
        self.assertIn("hold", kr.advice(self.db, "key", self.now, (0, 0), (0, 0)))

    def test_hpa_follows_replica_set(self):
        self.pod["metadata"]["ownerReferences"] = [
            {"controller": True, "kind": "ReplicaSet", "name": "api-hash"}]
        self.data["replicasets"] = [{"metadata": {"namespace": "sample", "name": "api-hash",
            "ownerReferences": [{"controller": True, "kind": "Deployment", "name": "api"}]}}]
        self.data["hpas"] = [{"metadata": {"namespace": "sample", "name": "scale"},
                             "spec": {"scaleTargetRef": {"kind": "Deployment", "name": "api"}}}]
        self.assertIn("HPA", self.report()["containers"][0]["hold"])
        del self.data["replicasets"]
        self.assertIn("incomplete", self.report()["containers"][0]["hold"])

    def test_stale_and_replaced_pods(self):
        self.now += 181
        result = self.report()
        self.assertTrue(result["coverage"]["partial"])
        self.assertEqual(result["coverage"]["ignored_pod_metrics"], 1)
        self.now -= 181
        self.pod["metadata"]["creationTimestamp"] = "2026-01-01T00:00:01Z"
        self.assertEqual(self.report()["coverage"]["measured_containers"], 0)

    def test_runtime_and_pressure(self):
        self.pod["status"]["containerStatuses"] = [{
            "name": "api", "lastState": {"terminated": {"reason": "OOMKilled"}},
            "restartCount": 5, "state": {"waiting": {"reason": "CrashLoopBackOff"}}}]
        self.data["metrics"][0]["containers"][0]["usage"] = {"cpu": "1900m", "memory": "950Mi"}
        self.assertTrue({"OOM", "RESTARTS", "WAITING", "MEMORY_PRESSURE", "CPU_PRESSURE"} <= self.checks())
        self.assertIn("hold", self.report()["containers"][0])

    def test_workload_and_node_findings(self):
        self.data["deployments"] = [{"metadata": {"namespace": "sample", "name": "web"},
            "spec": {"replicas": 3}, "status": {"readyReplicas": 1, "conditions": [
                {"type": "Progressing", "status": "False", "reason": "ProgressDeadlineExceeded"}]}}]
        self.data["nodes"] = [{"metadata": {"name": "worker"}, "status": {
            "conditions": [{"type": "DiskPressure", "status": "True"}],
            "allocatable": {"cpu": "4", "memory": "1Gi"}}}]
        self.data["node_metrics"] = [{"metadata": {"name": "worker"},
            "timestamp": "2026-01-01T00:00:00Z", "usage": {"cpu": "3800m", "memory": "700Mi"}}]
        self.assertTrue({"NODE_READY", "NODE_PRESSURE", "NODE_LOAD", "ROLLOUT_STALLED",
                         "REPLICA_GAP", "PVC"} <= self.checks())
        self.assertEqual(self.report()["nodes"][0]["cpu_percent_of_allocatable"], 95)

    def test_security_and_no_env_or_log_output(self):
        self.pod["spec"].update(hostPID=True, volumes=[{"hostPath": {"path": "PRIVATE_VALUE"}}],
            initContainers=[{"name": "setup", "securityContext": {"privileged": True}}],
            securityContext={"runAsUser": 0, "seccompProfile": {"type": "Unconfined"}})
        self.pod["spec"]["containers"][0]["env"] = [{"name": "PASS", "value": "PRIVATE_VALUE"}]
        self.pod["status"]["message"] = "PRIVATE_VALUE"
        self.assertTrue({"PRIVILEGED", "HOST_NAMESPACE", "HOST_VOLUME", "ESCALATION",
                         "ROOT_UID", "SECCOMP", "TRIVY_REPORTED"} <= self.checks())
        self.assertNotIn("PRIVATE_VALUE", json.dumps(self.report()))

    def test_trivy_summary_and_missing(self):
        self.data["trivy"][0]["report"] = {"summary": {"criticalCount": 1}}
        self.assertIn("TRIVY_SUMMARY", self.checks())
        del self.data["trivy"]
        self.assertEqual(self.report()["coverage"]["trivy"], "not requested")

    def test_healthy_read_and_no_history(self):
        self.data.pop("trivy")
        self.data["claims"] = []
        self.pod["spec"]["containers"][0]["securityContext"] = {}
        with patch.object(kr, "load_live", return_value=(self.data, {})), patch.object(
                kr.time, "time", return_value=self.now):
            code, out, _ = cli("--context", "lab", "-n", "sample", "--json")
        self.assertEqual(code, 0)
        self.assertNotIn("trial_request", out)
        self.assertEqual(json.loads(out)["findings"], [])

    def test_safe_scope(self):
        for args in [[], ["--context", "c"], ["-n", "demo"], ["--context", "c", "-n", "../other"],
                     ["--demo", "--history", "x"], ["--context", "c", "-n", "a", "--interval", "0"]]:
            with patch.object(subprocess, "run") as run:
                self.assertEqual(cli(*args)[0], 2)
                run.assert_not_called()

    def test_pagination(self):
        with patch.object(subprocess, "run") as run:
            run.side_effect = [subprocess.CompletedProcess([], 0, json.dumps(page)) for page in [
                {"items": [self.pod], "metadata": {"continue": "a/b+c"}},
                {"items": [self.pod]}]]
            self.assertEqual(len(kr.collect("oc", "ctx", "sample", "pods")), 2)
            self.assertIn("continue=a%2Fb%2Bc", run.call_args.args[0][-1])

    def test_scope_mismatch(self):
        with patch.object(subprocess, "run") as run:
            run.return_value.stdout = json.dumps({"items": [self.pod]})
            with self.assertRaises(ValueError):
                kr.collect("oc", "ctx", "other", "pods")

    def test_no_unauthorized_subcommands(self):
        with patch.object(subprocess, "run") as run:
            run.side_effect = subprocess.CalledProcessError(1, ["oc"], stderr=b"PRIVATE_VALUE")
            code, out, err = cli("--cli", "oc", "--context", "lab", "-n", "demo", "--json")
            self.assertEqual(code, 2)
            self.assertNotIn("PRIVATE_VALUE", out + err)
            self.assertIn("pods", json.loads(out)["coverage"]["unavailable"])
            for call in run.call_args_list:
                cmd = call.args[0]
                self.assertEqual(cmd[:4], ["oc", "--context=lab", "--request-timeout=30s", "get"])
                self.assertTrue(cmd[4].startswith("--raw=/api"))
                self.assertIn("/namespaces/demo/", cmd[4])
                self.assertNotIn("shell", call.kwargs)
                self.assertNotRegex(cmd[4], "nodes|secrets|exec|logs|vulnerabilityreports|configmaps")

    def test_end_to_end_mock_executable(self):
        with tempfile.TemporaryDirectory() as tmp:
            tool = Path(tmp) / "kubectl"
            tool.write_text("""#!/usr/bin/env python3
import sys,json
assert sys.argv[1:4] == ['--context=lab','--request-timeout=30s','get']
url=sys.argv[4]
assert url.startswith('--raw=/api') and '/namespaces/' not in url
if 'metrics.k8s.io/v1/' in url:
    sys.exit(1)
kind='List'
if 'metrics.k8s.io/v1beta1/' in url:
    kind='NodeMetricsList' if '/nodes?' in url else 'PodMetricsList'
print(json.dumps(dict(kind=kind,items=[])))
""")
            tool.chmod(0o700)
            env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"])
            result = subprocess.run([sys.executable, kr.__file__, "--all-namespaces", "--nodes",
                                     "--trivy", "--context", "lab", "--json", "--history", tmp+"/review.db"],
                                    env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            data = json.loads(result.stdout)
            self.assertEqual(data["coverage"]["trivy"], "no reports found")
            self.assertFalse(data["coverage"]["unavailable"])
            self.assertEqual(set(data["coverage"]["objects"]), set(kr.RESOURCES))
            self.assertEqual(os.stat(tmp+"/review.db").st_mode & 0o077, 0)
