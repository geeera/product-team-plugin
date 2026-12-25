"""The console scripts take a job's identity from its folder (ptlib/jobroot.py): `<runner home>/jobs/<job id>/`."""
try:  # first: no test may read real credentials or run `gh auth token` (tests/_isolation.py)
    from . import _isolation  # noqa: F401
except ImportError:  # `unittest discover -s tests` imports test modules without their package
    import _isolation  # noqa: F401
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(".claude") / "product-team" / "scripts"
JOB = "01JZZZZZZZZZZZZZZZZZZZZZZZ"
OTHER = "01JYYYYYYYYYYYYYYYYYYYYYYY"
TREE = "a" * 40
TOKEN = "tcj_" + "x" * 43
SHOW = ("import json, os, sys, tempfile; sys.path.insert(0, sys.argv[1]); before = dict(os.environ); import ptlib; "
        "from ptlib import gh; "
        "print(json.dumps({'env': dict(os.environ), 'temp': tempfile.gettempdir(), 'github': gh.API, "
        "'same': before == dict(os.environ)}))")


class JobRootTestCase(unittest.TestCase):
    def setUp(self):
        # Short: a job's socket path must fit the 104 bytes macOS gives it.
        self.home = Path(tempfile.mkdtemp(prefix="jr", dir="/tmp")).resolve()
        self.addCleanup(shutil.rmtree, self.home, True)

    def job(self, job_id=JOB):
        """A job folder as every runner release makes it, with the vendored scripts in its clone."""
        folder = self.home / "jobs" / job_id
        for name in ("home", "tmp", "sock"):
            (folder / name).mkdir(parents=True)
        self.scripts_in(folder / "clone" / SCRIPTS)
        return folder

    def scripts_in(self, target):
        shutil.copytree(ROOT / "scripts", target, ignore=shutil.ignore_patterns("__pycache__", "tc-design"))
        return target

    def env(self, **change):
        env = {"PATH": os.environ["PATH"], "HOME": str(self.home), "PYTHONDONTWRITEBYTECODE": "1"}
        env.update(change)
        return {name: value for name, value in env.items() if value is not None}

    def given(self, folder, **change):
        """The variables the runner sets for the job of `folder`."""
        return self.env(**{"TC_API_URL": "http://tc/api/v1", "TC_RUNNER_SOCKET": str(folder / "sock" / "tc.sock"),
                           "TC_JOB_TOKEN": TOKEN, "TC_PROJECT": "tc", "TC_JOB_ID": folder.name,
                           "TC_CONSOLE_URL": "https://console.example", "TMPDIR": str(folder / "tmp"), **change})

    def run_python(self, scripts, cwd, env, code=SHOW):
        return subprocess.run([sys.executable, "-c", code, str(scripts)], cwd=str(cwd), env=env, text=True,
                              capture_output=True, stdin=subprocess.DEVNULL, timeout=60)

    def shown(self, scripts, cwd, env):
        ran = self.run_python(scripts, cwd, env)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        return json.loads(ran.stdout)

    def refused(self, scripts, cwd, env, text):
        ran = self.run_python(scripts, cwd, env)
        self.assertEqual((ran.returncode, ran.stdout), (1, ""))
        self.assertIn(text, ran.stderr)
        self.assertNotIn("Traceback", ran.stderr)
        self.assertNotIn(TOKEN, ran.stderr)


class JobFolderTest(JobRootTestCase):
    def assert_identity(self, shown, folder):
        env = shown["env"]
        self.assertEqual(env["TC_JOB_ID"], folder.name)
        self.assertEqual(env["TC_API_URL"], "http://tc/api/v1")
        self.assertEqual(env["TC_RUNNER_SOCKET"], str(folder / "sock" / "tc.sock"))
        self.assertEqual(env["TMPDIR"], str(folder / "tmp"))
        self.assertEqual(shown["temp"], str(folder / "tmp"))

    def test_the_folder_names_the_job_the_socket_the_address_and_the_temp_folder(self):
        folder = self.job()
        other = {"TC_JOB_ID": OTHER, "TC_API_URL": "http://127.0.0.1:9/x", "TC_RUNNER_SOCKET": "/nowhere/tc.sock",
                 "TMPDIR": str(self.home)}
        for change in ({}, other, dict.fromkeys(other, ""), dict.fromkeys(other, None)):
            with self.subTest(change=change):
                env = self.given(folder, **change)
                self.assert_identity(self.shown(folder / "clone" / SCRIPTS, folder / "clone", env), folder)

    def test_the_scripts_own_place_is_enough_and_so_is_the_working_directory(self):
        folder = self.job()
        self.assert_identity(self.shown(folder / "clone" / SCRIPTS, self.home, self.env()), folder)
        self.assert_identity(self.shown(ROOT / "scripts", folder / "clone", self.env()), folder)

    def test_a_folder_reached_through_a_link_is_the_same_job(self):
        folder = self.job()
        link = self.home / "link"
        link.symlink_to(folder / "clone")
        self.assert_identity(self.shown(link / SCRIPTS, self.home, self.env()), folder)

    def test_service_addresses_are_the_built_in_ones_in_a_job(self):
        folder = self.job()
        env = self.given(folder, PT_GITHUB_API="http://127.0.0.1:9", PT_NTFY_SERVER="http://127.0.0.1:9",
                         TC_HANDOFF_FILE="/nowhere", PT_REPO="acme/tc")
        shown = self.shown(folder / "clone" / SCRIPTS, folder / "clone", env)
        self.assertEqual(shown["github"], "https://api.github.com")
        self.assertFalse({"PT_GITHUB_API", "PT_NTFY_SERVER", "TC_HANDOFF_FILE"} & set(shown["env"]))
        self.assertEqual({name: shown["env"][name] for name in ("TC_JOB_TOKEN", "TC_PROJECT", "PT_REPO")},
                         {"TC_JOB_TOKEN": TOKEN, "TC_PROJECT": "tc", "PT_REPO": "acme/tc"})

    def test_two_jobs_at_once_are_refused(self):
        folder, other = self.job(), self.job(OTHER)
        self.refused(folder / "clone" / SCRIPTS, other / "clone", self.given(folder), "two job folders")

    def test_the_read_only_plugin_copy_needs_a_job_folder_to_work_in(self):
        folder = self.job()
        for tree in (TREE, "b" * 64):
            with self.subTest(tree=len(tree)):
                copy = self.scripts_in(self.home / "plugin" / tree / "scripts")
                self.assert_identity(self.shown(copy, folder / "clone", self.env()), folder)
                self.refused(copy, "/", self.given(folder), "job folder")
                self.refused(copy, "/", self.env(), "job folder")

    def test_the_plugin_copy_serves_the_jobs_of_its_own_runner_only(self):
        copy = self.scripts_in(self.home / "runner" / "plugin" / TREE / "scripts")
        (self.home / "runner" / "jobs").mkdir()
        self.refused(copy, self.job() / "clone", self.env(), "job folder")

    def test_a_runner_job_without_its_folder_is_refused(self):
        folder = self.job()
        for change in ({}, {"TC_RUNNER_SOCKET": None}, {"TC_JOB_TOKEN": None}, {"TC_JOB_TOKEN": "local-job.e30"}):
            with self.subTest(change=change):
                self.refused(ROOT / "scripts", self.home, self.given(folder, **change), "job folder")


class OutsideARunnerJobTest(JobRootTestCase):
    def test_nothing_changes(self):
        local = {"TC_API_URL": "http://127.0.0.1:8787/api/v1", "TC_JOB_TOKEN": "local-job.e30", "TC_PROJECT": "tc",
                 "TC_JOB_ID": JOB}
        for change in ({}, local, {"PT_GITHUB_API": "http://127.0.0.1:9", "TMPDIR": str(self.home)}):
            with self.subTest(change=change):
                shown = self.shown(ROOT / "scripts", self.home, self.env(**change))
                self.assertTrue(shown["same"])
                self.assertEqual(shown["github"], change.get("PT_GITHUB_API", "https://api.github.com"))

    def test_a_folder_that_only_looks_like_a_job_is_none(self):
        for name in ("jobs/not-a-job", f"jobs/{JOB.lower()}", f"work/{JOB}"):
            folder = self.home / name
            folder.mkdir(parents=True)
            with self.subTest(name=name):
                self.assertTrue(self.shown(ROOT / "scripts", folder, self.env())["same"])


class ScriptTest(JobRootTestCase):
    """The scripts as a job starts them: `.claude/product-team/scripts/<name>` in the clone."""

    def serve(self, folder):
        """A console behind the job's socket that answers 404; returns the request lines it saw."""
        server, seen = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM), []
        server.bind(str(folder / "sock" / "tc.sock"))
        os.chmod(folder / "sock" / "tc.sock", 0o600)
        server.listen(8)

        def answer():
            while True:
                try:
                    conn, _ = server.accept()
                except OSError:
                    return
                with conn:
                    seen.append(conn.recv(65536).split(b"\r\n", 1)[0].decode())
                    conn.sendall(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")

        thread = threading.Thread(target=answer, daemon=True)
        thread.start()
        self.addCleanup(server.close)
        return seen

    def script(self, folder, name, *argv, **change):
        return subprocess.run([str(SCRIPTS / name), *argv], cwd=str(folder / "clone"), env=self.given(folder, **change),
                              text=True, capture_output=True, stdin=subprocess.DEVNULL, timeout=60)

    def test_the_console_is_asked_over_the_jobs_own_socket(self):
        folder = self.job()
        seen = self.serve(folder)
        for change in ({}, {"TC_RUNNER_SOCKET": "", "TC_API_URL": "http://127.0.0.1:9/x", "TC_JOB_ID": ""}):
            with self.subTest(change=change):
                seen.clear()
                ran = self.script(folder, "backlog", "show", "7", **change)
                self.assertEqual(ran.returncode, 1, ran.stderr)
                self.assertEqual(seen, ["GET /api/v1/projects/tc/items/7 HTTP/1.1"])

    def test_without_the_socket_nothing_else_is_asked(self):
        ran = self.script(self.job(), "backlog", "show", "7", TC_RUNNER_SOCKET="", TC_API_URL="http://127.0.0.1:9/x")
        self.assertEqual(ran.returncode, 1)
        self.assertIn("unreachable", ran.stderr)
        self.assertIn("FileNotFoundError", ran.stderr)

    def test_the_limits_of_a_job_hold_by_its_folder(self):
        text = self.home / "text.md"
        text.write_text("text", encoding="utf-8")
        ran = self.script(self.job(), "backlog", "comment", "7", "--body-file", str(text), TC_API_URL="",
                          TC_RUNNER_SOCKET="", TC_JOB_TOKEN="", TC_PROJECT="", TC_JOB_ID="")
        self.assertEqual(ran.returncode, 1)
        self.assertIn("standard input", ran.stderr)

    def test_every_script_starts_with_the_job_folder(self):
        """`ptlib` is the first thing a script imports from the plugin, and importing it is what fixes the identity."""
        for path in sorted((ROOT / "scripts").iterdir()):
            if path.is_file():
                text = path.read_text(encoding="utf-8")
                with self.subTest(script=path.name):
                    self.assertIn("\nfrom ptlib import ", text)
                    self.assertNotIn("os.environ", text.split("\nfrom ptlib import ", 1)[0].split('"""', 2)[2])


if __name__ == "__main__":
    unittest.main()
