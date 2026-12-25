"""The web app serves files from its own build folder and nothing else.

Unknown paths fall back to index.html (client-side routing), so the route takes
any path. A path that leaves the folder must be refused, never read.

Offline: the build folder is a throwaway one with a file beside it, and no
request here reaches Aito.
"""

import dataclasses
import tempfile
from pathlib import Path

import booktest as bt
from fastapi.testclient import TestClient

from company_ai.config import Config


def test_only_the_build_folder_is_served(t: bt.TestCaseRun) -> None:
    from company_ai import api
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        dist = root / "web_dist"
        (dist / "assets").mkdir(parents=True)
        (dist / "index.html").write_text("INDEX")
        (dist / "logo.svg").write_text("LOGO")
        (root / "outside.txt").write_text("OUTSIDE")
        (dist / "link.txt").symlink_to(root / "outside.txt")
        outside = str(root / "outside.txt")
        absolute = outside.replace("/", "%2F")
        cases = [
            ("the app", "/", 200, "INDEX"),
            ("a client-side route", "/deals", 200, "INDEX"),
            ("a file in the build", "/logo.svg", 200, "LOGO"),
            ("the parent folder", "/%2e%2e/outside.txt", 404, None),
            ("the parent, slash encoded", "/..%2Foutside.txt", 404, None),
            ("via the assets folder", "/assets/..%2F..%2Foutside.txt", 404, None),
            ("an absolute path, encoded", "/" + absolute, 404, None),
            ("an absolute path, two slashes", "/" + outside, 404, None),
            ("a link pointing out", "/link.txt", 404, None),
            ("a null byte", "/logo.svg%00", 404, None),
            # a backslash is an ordinary character in a Linux file name, so this
            # is an unknown route, not a way up
            ("a backslash", "/..%5Coutside.txt", 200, "INDEX"),
        ]
        saved, api.WEB_DIST = api.WEB_DIST, dist
        try:
            cfg = dataclasses.replace(Config.from_env(), public_demo=True, operator_email="",
                                      instance_url="https://demo.invalid/db/company-demo")
            client = TestClient(api.create_app(cfg))
            t.h1("a path inside the build is served; one that leaves it is a 404")
            wrong = []
            for label, path, status, body in cases:
                r = client.get("http://testserver" + path)
                leaked = "OUTSIDE" in r.text
                t.tln(f"  {label:30} -> {r.status_code} {'LEAKED' if leaked else r.text}")
                if leaked or r.status_code != status or (body and r.text != body):
                    wrong.append(label)
            assert not wrong, f"wrong answer for: {wrong}"
        finally:
            api.WEB_DIST = saved
