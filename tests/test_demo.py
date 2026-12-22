import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from demo.server import DemoServer


class DemoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.server = DemoServer(Path(self.tmp.name) / "memory.sqlite", port=0, ttl=300)
        self.worker = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.worker.start()
        self.base = self.server.origin

    def tearDown(self):
        self.server.shutdown()
        self.worker.join()
        self.server.server_close()
        self.tmp.cleanup()

    def post(self, action, session="a", *, origin=None, token=None, **data):
        request = urllib.request.Request(self.base + "/api", data=json.dumps(
            {"action": action, "session": session, **data}).encode(),
            headers={"Content-Type": "application/json",
                     "Origin": self.base if origin is None else origin,
                     "X-Demo-Token": self.server.token if token is None else token})
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as response:
            return response.code, json.load(response)

    def test_page_and_boundary(self):
        with urllib.request.urlopen(self.base, timeout=5) as response:
            self.assertIn("Agent Memory Lab", response.read().decode())
            self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
        self.assertEqual(self.post("snapshot", token="bad")[0], 403)
        self.assertEqual(self.post("snapshot", origin="https://outside.example")[0], 403)
        self.assertEqual(self.post("snapshot", session="bad path")[0], 400)

    def test_real_lifecycle_and_recall(self):
        status, snapshot = self.post("snapshot")
        self.assertEqual(status, 200, snapshot)
        self.assertEqual(snapshot["stats"]["records"], 0)
        status, write = self.post("append", text="Supplier quote A: 12000", kind="evidence")
        self.assertEqual(status, 200, write)
        record = write["record"]
        self.assertEqual(record["version"], 1)
        self.assertIsNotNone(record["expires_at"])
        self.assertEqual(write["stats"]["records"], 1)
        status, hidden = self.post("snapshot", session="b")
        self.assertEqual(status, 200, hidden)
        self.assertFalse(hidden["temp"])
        status, recall = self.post("recall", query="supplier", budget=4000)
        self.assertEqual(status, 200, recall)
        self.assertEqual(recall["context"]["included"], [[record["id"], 1]])
        status, tiny = self.post("recall", query="supplier", budget=2)
        self.assertEqual(status, 200, tiny)
        self.assertEqual(tiny["context"]["text"], "[]")
        self.assertEqual(tiny["context"]["omitted"], [[record["id"], 1]])
        self.assertEqual(self.post("promote", id=record["id"], key="saved")[0], 400)
        status, durable = self.post("promote", id=record["id"], key="saved", approved=True)
        self.assertEqual(status, 200, durable)
        self.assertEqual(durable["record"]["scope"], "durable")
        self.assertIn(record["id"], durable["record"]["source"])
        status, closed = self.post("end", approved=True)
        self.assertEqual(status, 200, closed)
        self.assertTrue(closed["stats"]["closed"])
        self.assertFalse(closed["temp"])
        self.assertEqual(closed["cleared"], 1)
        self.assertEqual(self.post("append", text="no")[0], 400)
        status, other = self.post("snapshot", session="b")
        self.assertEqual(status, 200, other)
        self.assertEqual(len(other["durable"]), 1)

    def test_checkpoint_revision(self):
        code, old = self.post("checkpoint", key="progress", text="step 1")
        self.assertEqual(code, 200, old)
        code, second = self.post("checkpoint", key="progress", text="step 2")
        self.assertEqual(code, 200, second)
        self.assertEqual(old["record"]["id"], second["record"]["id"])
        self.assertEqual(second["record"]["version"], 2)
        self.assertEqual(second["stats"]["revisions"], 2)


if __name__ == "__main__":
    unittest.main()
