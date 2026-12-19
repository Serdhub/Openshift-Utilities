import json
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import oc_checks as oc

ROOT = Path(__file__).resolve().parents[1]


def fixture(key):
    return json.loads((ROOT / "examples" / (key + ".json")).read_text())


def call(*args, stdin=""):
    capture = StringIO()
    with patch.object(sys, "argv", ["oc_checks.py", *args]), patch.object(
            sys, "stdin", StringIO(stdin)), redirect_stdout(capture), redirect_stderr(capture):
        code = oc.main()
    return code, capture.getvalue()


class Checks(unittest.TestCase):
    def test_examples(self):
        for name, match in {
                "operators": "Degraded=True", "pools": "readyMachineCount=2/3",
                "pods": "last=OOMKilled", "rollouts": "updatedReplicas=2/3",
                "claims": "phase=Pending class=zonal", "routes": "internal: Admitted=False"
        }.items():
            with self.subTest(name=name), patch.object(subprocess, "run") as run:
                rc, text = call(name, "--file", str(ROOT / "examples" / (name + ".json")))
                self.assertEqual(rc, 1)
                self.assertIn(match, text)
                self.assertIn("2 checked, 1 to review", text)
                data = fixture(name)
                data["items"] = data["items"][:1]
                self.assertEqual(call(name, "--file", "-", stdin=json.dumps(data))[0], 0)
                run.assert_not_called()

    def test_scope_and_only_get(self):
        with patch.object(subprocess, "run") as run:
            for name, (resource, kind, scoped) in oc.CHECKS.items():
                run.reset_mock()
                run.return_value.stdout = json.dumps({"kind": kind+"List", "items": []})
                flags = ["-n", "demo"] if scoped else []
                self.assertEqual(call(name, *flags)[0], 0)
                self.assertEqual(run.call_args.args[0],
                                 ["oc", "get", resource, "-o", "json", "--request-timeout=20s"] + flags)
                self.assertTrue(run.call_args.kwargs["check"])
                self.assertNotIn("shell", run.call_args.kwargs)

    def test_invalid_args_before_live_read(self):
        with patch.object(subprocess, "run") as run:
            for args in [("pods",), ("operators", "-n", "app"), ("claims", "-n", "a;pwd"),
                         ("pods", "-n", "app", "--file", "-")]:
                self.assertEqual(call(*args)[0], 2)
            run.assert_not_called()

    def test_live_failure(self):
        for err in (FileNotFoundError(), subprocess.CalledProcessError(1, ["oc"]),
                    subprocess.TimeoutExpired(["oc"], 60)):
            with patch.object(subprocess, "run", side_effect=err):
                self.assertEqual(call("operators")[0], 2)

    def test_bad_inputs(self):
        for raw in ("oops", "{}", json.dumps(fixture("routes")),
                    '{"kind":"List","items":[],"metadata":{"continue":"next"}}',
                    '{"kind":"List","items":[{}]}'):
            self.assertEqual(call("pods", "--file", "-", stdin=raw)[0], 2)

    def test_progressing_or_missing(self):
        op = fixture("operators")["items"][0]
        op["status"]["conditions"][-1]["status"] = "True"
        self.assertIn("Progressing=True", oc.operators(op))
        self.assertTrue(oc.operators({}))

    def test_paused_pool(self):
        obj = fixture("pools")["items"][0]
        obj["spec"]["paused"] = True
        self.assertEqual(oc.pools(obj), ["paused"])

    def test_pod_edges(self):
        self.assertEqual(oc.pods({"status": {"phase": "Succeeded"}}), [])
        obj = fixture("pods")["items"][0]
        obj["status"]["initContainerStatuses"] = [
            {"name": "init", "state": {"waiting": {"reason": "ImagePullBackOff"}}}]
        self.assertIn("init: ImagePullBackOff", oc.pods(obj))

    def test_scaled_to_zero_and_stale(self):
        obj = fixture("rollouts")["items"][0]
        obj["spec"]["replicas"] = 0
        obj["status"] = {"observedGeneration": 3}
        self.assertEqual(oc.rollouts(obj), [])
        obj["metadata"]["generation"] = 4
        self.assertTrue(oc.rollouts(obj))

    def test_resize(self):
        obj = fixture("claims")["items"][0]
        obj["status"]["conditions"] = [{"type": "FileSystemResizePending", "status": "True"}]
        self.assertIn("FileSystemResizePending", oc.claims(obj))

    def test_route_missing_status(self):
        self.assertEqual(oc.routes({}), ["no ingress status"])
        self.assertIn("?: Admitted=Missing", oc.routes({"status": {"ingress": [{}]}}))


if __name__ == "__main__":
    unittest.main()
