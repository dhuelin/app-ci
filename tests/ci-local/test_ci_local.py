"""Self-test for tools/ci-local: python3 tests/ci-local/test_ci_local.py

Real git, stand-ins for act, gh and the macOS keychain. With --real and act
installed, it also runs a small workflow through act itself.
"""
import contextlib
import io
import os
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
from unittest import mock

TOOL = Path(__file__).resolve().parents[2] / "tools/ci-local"
sys.dont_write_bytecode = True
loader = SourceFileLoader("ci_local", str(TOOL))
ci = module_from_spec(spec_from_loader("ci_local", loader))
loader.exec_module(ci)
REAL = "--real" in sys.argv and sys.argv.remove("--real") is None

DEPLOY = """name: CI
on:
  push:
    branches: [main]
  pull_request:
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - run: cat file.txt
  deploy:
    if: github.event_name != 'pull_request' && github.ref == 'refs/heads/main'
    needs: test
    runs-on: ubuntu-latest
    env:
      TOKEN: ${{ secrets.TOKEN }}
    steps:
      - run: test "$TOKEN" = "$(printf 'two\\nlines')" && test -z "$LEAK" && echo "deployed"
"""
FAKE_ACT = """#!/bin/sh
printf '%s\\n' "$@" > "$CI_TEST/args"; env > "$CI_TEST/env"; git rev-parse HEAD > "$CI_TEST/head"; cat file.txt > "$CI_TEST/file"
while [ $# -gt 0 ]; do [ "$1" = --secret-file ] && cat "$2" > "$CI_TEST/secrets"; shift; done
cat "$CI_TEST/output"; exit $(cat "$CI_TEST/code")
"""
FAKE_SECURITY = """#!/bin/sh
f="$CI_TEST/keychain"
if [ "$1" = -i ]; then sed 's/.* -w //' > "$f"; else cat "$f" 2>/dev/null; fi
"""


class Base(unittest.TestCase):
    def use(self, context):  # enterContext needs Python 3.11; macOS has 3.9
        value = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        return value

    def setUp(self):
        self.t = Path(self.use(tempfile.TemporaryDirectory()))
        self.bin = self.t / "bin"
        self.bin.mkdir()
        self.stand_ins()
        self.use(mock.patch.dict(os.environ, {
            "PATH": f"{self.bin}:{os.environ['PATH']}", "CI_TEST": str(self.t), "LEAK": "x",
            "GIT_CONFIG_GLOBAL": str(self.t / "gitconfig")}))
        self.use(mock.patch.object(ci, "HOME", self.t / "home"))
        self.use(mock.patch.object(ci, "KEEP_ENV", ci.KEEP_ENV | {"CI_TEST"}))
        (self.t / "gitconfig").write_text(
            "[user]\nname=t\nemail=t@localhost\n[init]\ndefaultBranch=main\n[advice]\ndetachedHead=false\n")
        self.output("[CI/test] 🏁  Job succeeded\n")
        self.origin, self.work = self.t / "acme/app.git", self.t / "app"
        self.git("init", "-q", "--bare", str(self.origin), cwd=self.t)
        self.git("init", "-q", str(self.work), cwd=self.t)
        self.git("remote", "add", "origin", str(self.origin))
        self.write(".github/workflows/deploy.yml", DEPLOY)
        self.write("file.txt", "main\n")
        self.commit("first")
        self.git("push", "-q", "origin", "main")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.work)

    def stand_ins(self):
        self.script("act", FAKE_ACT)
        self.script("security", FAKE_SECURITY)
        self.script("gh", "#!/bin/sh\n[ \"$1\" = auth ] && { echo token; exit; }\necho \"$@\" >> \"$CI_TEST/gh\"; cat \"$CI_TEST/gh.json\" 2>/dev/null; exit 0\n")

    def script(self, name, text):
        p = self.bin / name
        p.write_text(text)
        p.chmod(p.stat().st_mode | stat.S_IXUSR)

    def output(self, text, code=0):
        (self.t / "output").write_text(text)
        (self.t / "code").write_text(str(code))

    def git(self, *a, cwd=None):
        return subprocess.run(["git", *a], cwd=cwd or self.work, check=True, capture_output=True, text=True).stdout.strip()

    def write(self, name, text):
        p = self.work / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def commit(self, msg):
        self.git("add", ".")
        self.git("commit", "-qm", msg)
        return self.git("rev-parse", "HEAD")

    def tool(self, *a):
        """(exit code, output); a refusal is its message."""
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["ci-local", *a]), contextlib.redirect_stdout(out), \
                mock.patch.object(sys, "stdin", io.StringIO()):
            try:
                return ci.main(), out.getvalue()
            except ci.Stop as e:
                return str(e), out.getvalue()

    def store(self, name, value):
        f = self.t / "value"
        f.write_text(value)
        with mock.patch.object(ci.platform, "system", return_value="Darwin"):
            self.assertEqual(self.tool("secret", "set", name, "--file", str(f))[0], 0)

    def on_mac(self):
        self.use(mock.patch.object(ci.platform, "system", return_value="Darwin"))


class Check(Base):
    def test_runs_the_commit_not_the_folder(self):
        self.write("file.txt", "not committed\n")
        code, out = self.tool("check")
        self.assertEqual(code, 0, out)
        self.assertEqual((self.t / "file").read_text(), "main\n")
        self.assertIn("not committed", out)
        self.assertEqual(self.git("status", "--porcelain"), "M file.txt")

    def test_shell_tokens_do_not_reach_the_steps(self):
        self.tool("check")
        self.assertNotIn("LEAK=", (self.t / "env").read_text())

    def test_never_a_false_green(self):
        for text, code in (
            ("[CI/test] 🏁  Job succeeded\n[CI/ios] 🚧  Skipping unsupported platform -- x\n", 0),
            ("[CI/test] 🏁  Job succeeded\n[CI/Build [mac]] 🚧  Skipping unsupported platform -- x\n", 0),
            ("[CI/test] 🏁  Job succeeded\n[CI/b] 🏁  Job failed\n", 0),
            ("[CI/test] 🏁  Job succeeded\n", 1),
            ("Could not find any stages to run\n", 0),
            ("[CI/test]   | 🏁  Job succeeded\n", 0),
        ):
            self.output(text, code)
            self.assertEqual(self.tool("check")[0], 1, text)

    def test_only_pull_request_workflows(self):
        self.write(".github/workflows/ship.yml", "on: workflow_dispatch\njobs:\n  ship:\n    runs-on: ubuntu-latest\n")
        self.commit("ship")
        self.assertIn("not a pull request check", self.tool("check", "--workflow", "ship.yml", "--job", "ship")[0])
        self.assertFalse((self.t / "args").exists())

    def test_a_failed_report_keeps_the_result(self):
        self.script("gh", "#!/bin/sh\n[ $1 = auth ] && echo token || exit 1\n")
        code, out = self.tool("check", "--report")
        self.assertEqual(code, 0)
        self.assertIn("Warning", out)
        self.assertIn("deploy.yml: passed", out)

    def pr(self, full="acme/app", state="open"):
        import json
        self.git("checkout", "-qb", "feature/x")
        self.write("new.txt", "x")
        head = self.commit("change")
        self.git("push", "-q", "origin", "feature/x")
        self.git("checkout", "-q", "main")
        self.write("file.txt", "newer main\n")
        self.commit("second")
        self.git("push", "-q", "origin", "main")
        (self.t / "gh.json").write_text(json.dumps({
            "state": state, "head": {"sha": head, "ref": "feature/x", "repo": {"full_name": full}},
            "base": {"ref": "main", "sha": "old"}}))
        return head

    def test_pull_request_is_merged_into_its_base(self):
        head = self.pr()
        code, out = self.tool("check", "--pr", "7", "--report")
        self.assertEqual(code, 0, out)
        self.assertEqual((self.t / "file").read_text(), "newer main\n")
        self.assertIn(f"statuses/{head} -f context=local/deploy.yml -f state=success", (self.t / "gh").read_text())

    def test_foreign_or_closed_pull_request_is_refused(self):
        self.pr(full="stranger/app")
        self.assertIn("another repository", self.tool("check", "--pr", "7")[0])
        self.assertFalse((self.t / "args").exists())


class Live(Base):
    def test_needs_the_exact_confirmation(self):
        for a in ([], ["--confirm", "yes"], ["--confirm", "app deploy.yml v1"]):
            self.assertIn("Not started", self.tool("live", "deploy.yml", "--ref", "main", *a)[0])
        self.assertFalse((self.t / "args").exists())

    def test_builds_what_github_has(self):
        pushed = self.git("rev-parse", "HEAD")
        self.write("file.txt", "local only\n")
        self.commit("not pushed")
        code, out = self.tool("live", "deploy.yml", "--ref", "main", "--confirm", "app deploy.yml main")
        self.assertEqual(code, 0, out)
        self.assertEqual((self.t / "head").read_text().strip(), pushed)

    def test_local_tag_is_refused(self):
        self.git("tag", "v1")
        self.assertIn("no branch or tag", self.tool("live", "deploy.yml", "--ref", "v1", "--confirm", "app deploy.yml v1")[0])

    def test_what_only_github_can_do_is_refused(self):
        self.write(".github/workflows/a.yml", "on:\n  push:\npermissions:\n  id-token: write\n")
        self.write(".github/workflows/b.yml", "on: push\njobs:\n  a:\n    env:\n      N: ${{ github.run_number }}\n")
        self.commit("more")
        self.git("push", "-q", "origin", "main")
        self.assertIn("identity", self.tool("live", "a.yml", "--ref", "main", "--confirm", "app a.yml main")[0])
        self.assertIn("--run-number", self.tool("live", "b.yml", "--ref", "main", "--confirm", "app b.yml main")[0])
        self.assertEqual(self.tool("live", "b.yml", "--ref", "main", "--confirm", "app b.yml main", "--run-number", "9")[0], 0)
        self.assertIn("GITHUB_RUN_NUMBER=9", (self.t / "args").read_text())


    def test_variables(self):
        self.write(".github/workflows/v.yml", "on: push\njobs:\n  a:\n    environment: store\n    env:\n      N: ${{ vars.N }}\n")
        self.commit("vars")
        self.git("push", "-q", "origin", "main")
        self.script("gh", """#!/bin/sh
case "$2" in
  */environments/store/variables*) echo '{"variables":[{"name":"N","value":"draft"}]}';;
  */environments*) echo '{"environments":[{"name":"store"},{"name":"other"}]}';;
  */actions/variables*) echo '{"variables":[{"name":"N","value":"x"},{"name":"M","value":"y"}]}';;
  *) echo token;;
esac
""")
        self.script("act", FAKE_ACT.replace("cat file.txt", "for a; do case $a in */vars.yml) cat $a > $CI_TEST/vars;; esac; done; cat file.txt"))
        code, out = self.tool("live", "v.yml", "--ref", "main", "--confirm", "app v.yml main")
        self.assertEqual(code, 0, out)
        self.assertEqual((self.t / "vars").read_text(), '{"N": "draft", "M": "y"}')


class Secrets(Base):
    def test_every_line_is_masked(self):
        self.on_mac()
        self.store("TOKEN", "first-line\nsecond-line")
        self.output("[CI/test]   | second-line first-line\n[CI/test] 🏁  Job succeeded\n")
        out = self.tool("check", "--secrets")[1]
        self.assertIn("| *** ***", out)
        logs = list((ci.HOME / "logs").iterdir())
        self.assertNotIn("-line", logs[0].read_text())
        self.assertEqual(logs[0].stat().st_mode & 0o777, 0o600)

    def test_leftovers_are_removed(self):
        d = ci.HOME / "actions/0123456789abcdef/tmp"
        d.mkdir(parents=True)
        self.tool("check")
        self.assertFalse(d.parent.exists())
        self.assertTrue(ci.HOME.exists())

    def test_round_trip(self):
        self.on_mac()
        self.store("TOKEN", "two\nlines\n")
        self.store("OTHER", "unused")
        f = ci.HOME / "secrets/acme/app/TOKEN"
        self.assertNotIn(b"lines", f.read_bytes())
        self.assertEqual(f.stat().st_mode & 0o777, 0o600)
        out = self.tool("check")[1]
        self.assertIn("without these secrets: TOKEN", out)
        self.assertNotIn("TOKEN\": \"two", (self.t / "secrets").read_text())
        code, out = self.tool("check", "--secrets")
        self.assertEqual(code, 0, out)
        self.assertEqual((self.t / "secrets").read_text(), '{"TOKEN": "two\\nlines", "GITHUB_TOKEN": "token"}')
        self.assertEqual(self.tool("secret", "list")[1], "OTHER\nTOKEN\n")
        self.tool("secret", "delete", "TOKEN")
        self.assertFalse(f.exists())


class Reading(unittest.TestCase):
    def test_events(self):
        for text, want in (("on: push\n", ["push"]), ("on: [push, pull_request]\n", ["push", "pull_request"]),
                           ("on:\n  push:\n    tags: ['v*']\n  schedule:\n    - cron: x\njobs:\n  a:\n", ["push", "schedule"]),
                           ("on: [push,\n  pull_request]\njobs:\n", ["push", "pull_request"]),
                           ("on:\n  [push,\n  pull_request]\njobs:\n", ["push", "pull_request"]),
                           ("on: # when\n    push:\n        branches: [main]\n    pull_request:\njobs:\n", ["push", "pull_request"]),
                           ("on:\n- push\n- pull_request\njobs:\n", ["push", "pull_request"]),
                           ("on:\n  - push\n  - pull_request\n", ["push", "pull_request"])):
            self.assertEqual(ci.events_of(text), want)

    def test_unreadable_events_stop(self):
        for text in ("on: {push: {}}\n", "jobs:\n", "on:\n  surprise:\n"):
            with self.assertRaises(ci.Stop):
                ci.events_of(text)

    def test_secret_names(self):
        self.assertEqual(ci.secret_names("${{ secrets.A }} ${{ secrets.GITHUB_TOKEN }}\n env-secret-1: B_C\n secret-name-1: D\n source named-secrets.sh"),
                         {"A", "B_C", "D"})


@unittest.skipUnless(REAL, "needs act: add --real")
class Android(unittest.TestCase):
    def test_sdk_is_found_or_named_as_missing(self):
        for made in (True, False):
            with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"PATH": "x"}, clear=True), \
                    mock.patch.object(ci.Path, "home", return_value=Path(d)), \
                    mock.patch.object(ci.platform, "system", return_value="Linux"), \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                sdk = Path(d) / "Android/Sdk"
                if made:
                    sdk.mkdir(parents=True)
                env = ci.job_environment("run: ./gradlew test")
            self.assertEqual(env.get("ANDROID_HOME"), str(sdk) if made else None)
            self.assertEqual("No Android SDK found" in out.getvalue(), not made)


class RealAct(Base):
    def stand_ins(self):
        self.script("security", FAKE_SECURITY)
        self.script("gh", "#!/bin/sh\necho token\n")

    def slow_run(self):
        self.write(".github/workflows/deploy.yml", """on: pull_request
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - run: echo started && sleep 50
      - if: always()
        run: touch "$CI_TEST/cleaned"
""")
        if self.git("status", "--porcelain"):
            self.commit("slow")
        patched = self.t / "tool"
        patched.write_text(TOOL.read_text().replace("KEEP_ENV = {", 'KEEP_ENV = {"CI_TEST",', 1))
        p = subprocess.Popen([sys.executable, str(patched), "check"], stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True,
                             env={**os.environ, "CI_LOCAL_HOME": str(self.t / "home2")})
        for line in p.stdout:
            if "| started" in line:
                return p
        self.fail("the job did not start")

    def cleaned(self, p):
        self.assertTrue((self.t / "cleaned").exists())
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual([d for d in (self.t / "home2/actions").iterdir() if len(d.name) == 16], [])

    def test_a_stopped_run_cleans_up(self):
        for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            with self.subTest(s):
                p = self.slow_run()
                p.send_signal(s)
                p.communicate(timeout=40)
                self.cleaned(p)
                (self.t / "cleaned").unlink()

    def test_a_closed_terminal_cleans_up(self):
        p = self.slow_run()
        p.stdout.close()
        p.send_signal(signal.SIGHUP)
        p.wait(40)
        self.cleaned(p)

    def test_files_have_normal_modes(self):
        self.write(".github/workflows/deploy.yml", """on: pull_request
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - run: touch new && ls -l file.txt new | cut -c1-10
""")
        self.commit("modes")
        out = self.tool("check")[1]
        self.assertEqual(out.count("| -rw-r--r--"), 2, out)

    def test_check_and_deploy(self):
        self.store("TOKEN", "two\nlines")
        with mock.patch.object(ci, "master_key", return_value=(self.t / "keychain").read_text().strip()):
            code, out = self.tool("check")
            self.assertEqual(code, 0, out)
            self.assertNotIn("deployed", out)
            code, out = self.tool("live", "deploy.yml", "--ref", "main", "--confirm", "app deploy.yml main")
            self.assertEqual(code, 0, out)
            self.assertIn("| deployed", out)


if __name__ == "__main__":
    unittest.main()
