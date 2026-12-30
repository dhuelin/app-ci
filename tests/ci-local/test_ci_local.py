"""Self-test for tools/ci-local: python3 tests/ci-local/test_ci_local.py

Real git, stand-ins for act, gh and the macOS keychain. With --real and act
installed, it also runs a small workflow through act itself.
"""
import contextlib
import io
import os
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
    def setUp(self):
        self.t = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.bin = self.t / "bin"
        self.bin.mkdir()
        self.stand_ins()
        self.enterContext(mock.patch.dict(os.environ, {
            "PATH": f"{self.bin}:{os.environ['PATH']}", "CI_TEST": str(self.t), "LEAK": "x",
            "GIT_CONFIG_GLOBAL": str(self.t / "gitconfig")}))
        self.enterContext(mock.patch.object(ci, "HOME", self.t / "home"))
        self.enterContext(mock.patch.object(ci, "KEEP_ENV", ci.KEEP_ENV | {"CI_TEST"}))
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
        self.enterContext(mock.patch.object(ci.platform, "system", return_value="Darwin"))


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
            ("[CI/test] 🏁  Job succeeded\n[CI/b] 🏁  Job failed\n", 0),
            ("[CI/test] 🏁  Job succeeded\n", 1),
            ("Could not find any stages to run\n", 0),
            ("[CI/test]   | 🏁  Job succeeded\n", 0),
        ):
            self.output(text, code)
            self.assertEqual(self.tool("check")[0], 1, text)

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
        for a in ([], ["--confirm", "yes"], ["--confirm", "app v1"]):
            self.assertIn("Not started", self.tool("live", "deploy.yml", "--ref", "main", *a)[0])
        self.assertFalse((self.t / "args").exists())

    def test_builds_what_github_has(self):
        pushed = self.git("rev-parse", "HEAD")
        self.write("file.txt", "local only\n")
        self.commit("not pushed")
        code, out = self.tool("live", "deploy.yml", "--ref", "main", "--confirm", "app main")
        self.assertEqual(code, 0, out)
        self.assertEqual((self.t / "head").read_text().strip(), pushed)

    def test_local_tag_is_refused(self):
        self.git("tag", "v1")
        self.assertIn("no branch or tag", self.tool("live", "deploy.yml", "--ref", "v1", "--confirm", "app v1")[0])

    def test_what_only_github_can_do_is_refused(self):
        self.write(".github/workflows/a.yml", "on:\n  push:\npermissions:\n  id-token: write\n")
        self.write(".github/workflows/b.yml", "on: push\njobs:\n  a:\n    env:\n      N: ${{ github.run_number }}\n")
        self.commit("more")
        self.git("push", "-q", "origin", "main")
        self.assertIn("identity", self.tool("live", "a.yml", "--ref", "main", "--confirm", "app main")[0])
        self.assertIn("--run-number", self.tool("live", "b.yml", "--ref", "main", "--confirm", "app main")[0])
        self.assertEqual(self.tool("live", "b.yml", "--ref", "main", "--confirm", "app main", "--run-number", "9")[0], 0)
        self.assertIn("GITHUB_RUN_NUMBER=9", (self.t / "args").read_text())


class Secrets(Base):
    def test_round_trip(self):
        self.on_mac()
        self.store("TOKEN", "two\nlines\n")
        self.store("OTHER", "unused")
        f = ci.HOME / "secrets/acme/app/TOKEN"
        self.assertNotIn(b"lines", f.read_bytes())
        self.assertEqual(f.stat().st_mode & 0o777, 0o600)
        code, out = self.tool("check")
        self.assertEqual(code, 0, out)
        self.assertEqual((self.t / "secrets").read_text(), '{"TOKEN": "two\\nlines", "GITHUB_TOKEN": "token"}')
        self.assertEqual(self.tool("secret", "list")[1], "OTHER\nTOKEN\n")
        self.tool("secret", "delete", "TOKEN")
        self.assertFalse(f.exists())


class Reading(unittest.TestCase):
    def test_events(self):
        for text, want in (("on: push\n", ["push"]), ("on: [push, pull_request]\n", ["push", "pull_request"]),
                           ("on:\n  push:\n    tags: ['v*']\n  schedule:\n    - cron: x\njobs:\n  a:\n", ["push", "schedule"]),
                           ("on:\n  - push\n  - pull_request\n", ["push", "pull_request"])):
            self.assertEqual(ci.events_of(text), want)

    def test_secret_names(self):
        self.assertEqual(ci.secret_names("${{ secrets.A }} ${{ secrets.GITHUB_TOKEN }}\n env-secret-1: B_C\n"), {"A", "B_C"})


@unittest.skipUnless(REAL, "needs act: add --real")
class RealAct(Base):
    def stand_ins(self):
        self.script("security", FAKE_SECURITY)
        self.script("gh", "#!/bin/sh\necho token\n")

    def test_check_and_deploy(self):
        self.store("TOKEN", "two\nlines")
        with mock.patch.object(ci, "master_key", return_value=(self.t / "keychain").read_text().strip()):
            code, out = self.tool("check")
            self.assertEqual(code, 0, out)
            self.assertNotIn("deployed", out)
            code, out = self.tool("live", "deploy.yml", "--ref", "main", "--confirm", "app main")
            self.assertEqual(code, 0, out)
            self.assertIn("| deployed", out)


if __name__ == "__main__":
    unittest.main()
