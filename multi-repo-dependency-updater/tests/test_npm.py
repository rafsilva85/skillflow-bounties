"""Run real npm against generated packages on a temporary loopback registry."""
import hashlib
import json
import shutil
import sys
import tarfile
import tempfile
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO, StringIO
from pathlib import Path
from threading import Thread
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import update


def fixtures(url):
    routes = {}
    for name, versions in {"demo": ["1.0.0", "1.0.1", "2.0.0"], "legacy": ["1.0.0"]}.items():
        docs = {"name": name, "versions": {}, "dist-tags": {"latest": versions[-1]}}
        for version in versions:
            # An enabled lifecycle script would fail the install.
            data = {"name": name, "version": version, "scripts": {"postinstall": "exit 42"}}
            if name == "legacy":
                data["peerDependencies"] = {"demo": "^1.0.0"}
            raw = json.dumps(data).encode()
            tar = BytesIO()
            with tarfile.open(fileobj=tar, mode="w:gz") as handle:
                entry = tarfile.TarInfo("package/package.json")
                entry.size = len(raw)
                handle.addfile(entry, BytesIO(raw))
            path = f"{name}/-/{name}-{version}.tgz"
            routes["/" + path] = tar.getvalue()
            data["dist"] = {"tarball": url + path, "shasum": hashlib.sha1(tar.getvalue()).hexdigest()}
            docs["versions"][version] = data
        routes["/" + name] = json.dumps(docs).encode()
    return routes


@unittest.skipUnless(shutil.which("npm"), "npm is required for the local integration check")
class NpmTest(unittest.TestCase):
    def test_plan_conflict_apply_and_repeat(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            cache = base / "cache"
            requests = []

            class Handler(BaseHTTPRequestHandler):
                def log_message(self, *unused):
                    pass

                def do_GET(self):
                    requests.append(self.path)
                    body = routes.get(self.path)
                    if not body:
                        self.send_error(404)
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream"
                                     if self.path.endswith(".tgz") else "application/json")
                    self.send_header("Cache-Control", "public, max-age=3600")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            registry = f"http://127.0.0.1:{server.server_port}/"
            routes = fixtures(registry)
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(server.server_close)
            self.addCleanup(thread.join)
            self.addCleanup(server.shutdown)
            a, b = base / "app", base / "tools"
            with patch.object(update, "REGISTRY", registry):
                for project in (a, b):
                    project.mkdir()
                    manifest = {"name": project.name, "private": True, "version": "1.0.0",
                                "scripts": {"preinstall": "exit 43"},
                                "dependencies": {"demo": "1.0.0"}}
                    if project == b:
                        manifest["dependencies"]["legacy"] = "1.0.0"
                    (project / "package.json").write_text(json.dumps(manifest))
                    update.run_npm(project, ["install", "--package-lock-only"], cache, True)

                def command(target, *args, code=0):
                    stream = StringIO()
                    with redirect_stdout(stream):
                        status = update.main([target, str(a), str(b), "--cache", str(cache), *args])
                    self.assertEqual(status, code, stream.getvalue())
                    return json.loads(stream.getvalue())["projects"]

                originals = [update.read_pair(p) for p in (a, b)]
                rows = command("demo@1.0.1", "--online")
                self.assertEqual([r["status"] for r in rows], ["planned", "planned"])
                self.assertEqual([update.read_pair(p) for p in (a, b)], originals)
                self.assertIn("/demo", requests)
                requests.clear()
                result = command("demo@1.0.1", "--apply", rows[0]["review_id"])
                self.assertEqual([r["status"] for r in result], ["applied", "planned"])
                self.assertEqual(update.read_pair(b), originals[1])
                again = command("demo@1.0.1")
                self.assertEqual(again[0]["status"], "unchanged")
                self.assertEqual(requests, [])
                major = command("demo@2.0.0", "--online", "--allow-major", code=1)
                self.assertEqual(major[0]["status"], "planned")
                self.assertEqual(major[1]["status"], "blocked")
                self.assertIn("ERESOLVE", major[1]["reason"])
                self.assertEqual(update.read_pair(b), originals[1])
                self.assertFalse(any((p / "node_modules").exists() for p in (a, b)))


if __name__ == "__main__":
    unittest.main()
