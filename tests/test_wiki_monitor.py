import importlib.util
from pathlib import Path
import unittest


spec = importlib.util.spec_from_file_location(
    "wiki_monitor", Path(__file__).resolve().parents[1] / "scripts/homelab/wiki_monitor.py")
monitor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(monitor)
REVISIONS = {"repository": "a" * 40, "BKDiablo": "b" * 40, "BTDiablo": "c" * 40}


class FakeClient:
    def __init__(self, deployed=REVISIONS, runs=()):
        self.deployed = deployed
        self.runs = [{"status": status, "conclusion": conclusion} for status, conclusion in runs]
        self.dispatches = []

    def request(self, url, **kwargs):
        return self.deployed

    def api(self, path, **kwargs):
        if "/contents/.gitmodules" in path:
            return ('[submodule "bkdiablo.mpq"]\nurl=https://github.com/example/bk\nbranch=bk/main\n'
                    '[submodule "BTDiablo"]\nurl=https://github.com/example/bt.git\nbranch=bt\n')
        if "/commits/" in path:
            if not path.startswith("example/bk/"):
                raise AssertionError(path)
            return {"sha": REVISIONS["BKDiablo"]}
        if "/runs?" in path:
            return {"workflow_runs": self.runs}
        if path.endswith("/dispatches"):
            self.dispatches.append(kwargs["payload"])
            return None
        raise AssertionError(path)


class TestWikiMonitor(unittest.TestCase):
    def test_unchanged_sources_do_not_dispatch(self):
        client = FakeClient()
        self.assertEqual("current", monitor.check(client))
        self.assertEqual([], client.dispatches)

    def test_a_new_bkdiablo_commit_dispatches(self):
        client = FakeClient({**REVISIONS, "BKDiablo": "d" * 40}, runs=[("completed", "success")])
        self.assertEqual("dispatched", monitor.check(client))
        self.assertEqual([{"ref": "main", "inputs": {"reason": "BKDiablo update"}}], client.dispatches)

    def test_other_changes_wait_for_a_manual_deploy(self):
        for source in ("repository", "BTDiablo"):
            with self.subTest(source=source):
                client = FakeClient({**REVISIONS, source: "d" * 40})
                self.assertEqual("current", monitor.check(client))
                self.assertEqual([], client.dispatches)

    def test_active_runs_prevent_duplicate_dispatches(self):
        for status in ("queued", "in_progress", "waiting", "pending", "requested"):
            with self.subTest(status=status):
                client = FakeClient(None, runs=[("completed", "success"), (status, None)])
                self.assertEqual("busy", monitor.check(client))
                self.assertEqual([], client.dispatches)

    def test_a_failed_run_is_not_repeated_every_tick(self):
        for conclusion in ("failure", "cancelled", "timed_out"):
            with self.subTest(conclusion=conclusion):
                client = FakeClient(None, runs=[("completed", conclusion), ("completed", "success")])
                self.assertEqual("waiting", monitor.check(client))
                self.assertEqual([], client.dispatches)

    def test_the_reason_is_an_option_of_the_workflow(self):
        workflow = Path(__file__).resolve().parents[1] / ".github/workflows" / monitor.WORKFLOW
        self.assertIn('- "BKDiablo update"', workflow.read_text(encoding="utf-8"))

    def test_missing_marker_bootstraps(self):
        self.assertEqual("dispatched", monitor.check(FakeClient(None)))

    def test_bad_marker_does_not_dispatch(self):
        for marker in ([], {}, {**REVISIONS, "BKDiablo": "invalid"}):
            client = FakeClient(marker)
            with self.assertRaises(ValueError):
                monitor.check(client)
            self.assertEqual([], client.dispatches)

    def test_dry_run_does_not_dispatch(self):
        client = FakeClient(None)
        self.assertEqual("dry-run", monitor.check(client, dry_run=True))
        self.assertEqual([], client.dispatches)

    def test_network_failure_does_not_dispatch(self):
        client = FakeClient()
        def unavailable(*args, **kwargs):
            raise RuntimeError("HTTP 503")
        client.request = unavailable
        with self.assertRaisesRegex(RuntimeError, "503"):
            monitor.check(client)
        self.assertEqual([], client.dispatches)


if __name__ == "__main__":
    unittest.main()
