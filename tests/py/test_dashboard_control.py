"""The dashboard's controls (dashboard/control.py): who may ask, what may be
asked, and the argv each ask becomes. Nothing here starts a driver: the
runner is stubbed."""

import http.client
import importlib.util
import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("dash_serve_control", HERE / "dashboard" / "serve.py")
serve = importlib.util.module_from_spec(spec)
spec.loader.exec_module(serve)
control = serve.control
# never the real logs/.dashboard-key
control.KEY_FILE = Path(tempfile.mkdtemp()) / ".dashboard-key"
control._key = None
COOKIE = f"{control.COOKIE}={control.key()}"

GOOD = {
    "Host": "127.0.0.1:8780",
    "Origin": "http://127.0.0.1:8780",
    "Content-Type": "application/json",
    "Sec-Fetch-Site": "same-origin",
    "X-Harnest-Control": control.TOKEN,
    "Cookie": COOKIE,
}


def proc(pid, driver, parent=None):
    return {"pid": pid, "driver": driver, "parent": parent}


class Check(unittest.TestCase):
    def refused(self, code, peer="127.0.0.1", method="POST", **over):
        h = {k: v for k, v in {**GOOD, **over}.items() if v is not None}
        with self.assertRaises(control.Refused) as cm:
            control.check(peer, h, method)
        self.assertEqual(cm.exception.code, code)

    def test_this_pages_request_passes(self):
        control.check("127.0.0.1", GOOD)
        control.check("::ffff:127.0.0.1", GOOD)
        control.check("::1", {**GOOD, "Host": "[::1]:8780", "Origin": "http://[::1]:8780"})
        control.check("127.0.0.1", {**GOOD, "Host": "localhost:8780", "Origin": "http://localhost:8780"})

    def test_a_lan_peer_is_refused(self):
        self.refused(403, peer="192.168.1.20")

    def test_only_a_loopback_host(self):
        # DNS rebinding, an mDNS name, a LAN address: none may act
        for host in ("evil.example:8780", "mac.local:8780", "192.168.1.5:8780"):
            self.refused(403, Host=host, Origin="http://" + host)

    def test_cross_site_requests_are_refused(self):
        self.refused(403, Origin="http://evil.example")
        self.refused(403, Origin=None)
        self.refused(403, **{"Sec-Fetch-Site": "cross-site"})
        self.refused(403, **{"Sec-Fetch-Site": "same-site"})

    def test_a_simple_request_content_type_is_refused(self):
        # text/plain and form posts need no preflight: never accepted
        self.refused(415, **{"Content-Type": "text/plain"})
        self.refused(415, **{"Content-Type": "application/x-www-form-urlencoded"})

    def test_the_token_is_required(self):
        self.refused(403, **{"X-Harnest-Control": None})
        self.refused(403, **{"X-Harnest-Control": "x" * 43})

    def test_the_unlock_cookie_is_required(self):
        # a proxy on this machine makes peer and Host loopback: the cookie is what it lacks
        self.refused(403, Cookie=None)
        self.refused(403, Cookie=f"{control.COOKIE}={'x' * 43}")
        self.refused(403, method="GET", Cookie=None)
        control.check("127.0.0.1", {**GOOD, "Cookie": f"other=1; {COOKIE}; more=2"})


class Key(unittest.TestCase):
    def test_command_output_never_carries_the_key(self):
        out = "dashboard: running\n  controls: open http://127.0.0.1:8780/unlock?key=abc_DEF-123 once"
        self.assertNotIn("abc_DEF-123", control.scrub(out))
        self.assertIn("key=<redacted>", control.scrub(out))

    def test_made_once_private_and_kept(self):
        path = Path(tempfile.mkdtemp()) / "k"
        saved = control._key
        self.addCleanup(setattr, control, "_key", saved)
        k = control.key(path)
        self.assertGreaterEqual(len(k), 32)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(control.key(path), k)  # a restart reads the same key
        path.write_text("short\n")
        self.assertNotEqual(control.key(path), "short")  # a weak key is replaced


class Plan(unittest.TestCase):
    def setUp(self):
        self.profile = serve.control.load()
        self.logs = Path(tempfile.mkdtemp())
        self.loop_servers = [s.name for s in self.profile.servers if s.loop]

    def plan(self, body, procs=()):
        return control.plan(body, list(procs), self.profile, self.logs)

    def refused(self, code, body, procs=()):
        with self.assertRaises(control.Refused) as cm:
            self.plan(body, procs)
        self.assertEqual(cm.exception.code, code, cm.exception.msg)
        return cm.exception.msg

    def test_unknown_or_malformed_asks(self):
        self.refused(400, {"action": "shell"})
        with self.assertRaises(control.Refused):
            control.plan(["loop.start"], [], self.profile, self.logs)

    def test_loop_start_every_server(self):
        c = self.plan({"action": "loop.start", "servers": self.loop_servers})
        self.assertEqual(c.argv, ["/bin/zsh", str(control.LOOP_ZSH), "start"])
        self.assertEqual(c.env, {"DRAIN": None})
        self.assertFalse(c.detach)

    def test_loop_start_one_server_and_drain(self):
        c = self.plan({"action": "loop.start", "servers": [self.loop_servers[-1]], "drain": True})
        self.assertEqual(c.argv[-2:], ["--servers", self.loop_servers[-1]])
        self.assertEqual(c.env, {"DRAIN": "1"})

    def test_loop_start_checks_its_values(self):
        self.refused(400, {"action": "loop.start", "servers": ["lem,evil"]})
        self.refused(400, {"action": "loop.start", "servers": ["--only=x"]})
        self.refused(400, {"action": "loop.start", "servers": "lem"})
        self.refused(400, {"action": "loop.start", "drain": "yes"})
        # a regression-only server is no loop server
        regression_only = [s.name for s in self.profile.servers if not s.loop]
        if regression_only:
            self.refused(400, {"action": "loop.start", "servers": regression_only})

    def test_loop_start_and_stop_follow_whats_running(self):
        self.refused(409, {"action": "loop.start"}, [proc(7, "loop")])
        self.refused(409, {"action": "loop.stop"})
        c = self.plan({"action": "loop.stop"}, [proc(7, "loop")])
        self.assertEqual(c.argv[-1], "stop")
        self.assertTrue(c.detach)
        c = self.plan({"action": "loop.stop", "now": True}, [proc(7, "loop")])
        self.assertEqual(c.argv[-2:], ["stop", "--now"])

    def test_regression_start(self):
        c = self.plan({"action": "regression.start", "level": "smoke"})
        self.assertEqual(c.argv[1:], ["-m", "harness.drivers.fleet", "smoke"])
        self.assertEqual(c.env, {"FLEET_SERVERS": None, "REGRESSION_CASES": None, "AGENT_USERS": None})
        self.assertTrue(c.detach)
        c = self.plan(
            {"action": "regression.start", "level": "all", "servers": ["mini-ai"], "cases": "C-F1538, SE-F085 C-F1538"}
        )
        self.assertEqual(c.argv[-1], "all")
        self.assertEqual(
            c.env, {"FLEET_SERVERS": "mini-ai", "REGRESSION_CASES": "C-F1538 SE-F085", "AGENT_USERS": None}
        )
        c = self.plan({"action": "regression.start", "level": "security", "rotate": True})
        self.assertEqual(c.argv[-2:], ["--rotate", "security"])

    def test_regression_start_checks_its_values(self):
        self.refused(400, {"action": "regression.start", "level": "smoke; rm -rf ~"})
        self.refused(400, {"action": "regression.start", "level": "--plan"})
        self.refused(400, {"action": "regression.start"})
        self.refused(400, {"action": "regression.start", "level": "smoke", "servers": ["http://169.254.169.254"]})
        self.refused(400, {"action": "regression.start", "level": "smoke", "cases": "C-F1 $(id)"})
        self.refused(400, {"action": "regression.start", "level": "smoke", "cases": "--plan"})
        self.refused(400, {"action": "regression.start", "level": "smoke", "cases": ["C-F1"]})
        self.refused(
            400, {"action": "regression.start", "level": "smoke", "cases": " ".join(f"C-F{i}" for i in range(400))}
        )
        self.refused(400, {"action": "regression.start", "level": "smoke", "rotate": True, "cases": "C-F1"})

    def test_regression_start_refuses_while_one_runs(self):
        self.refused(409, {"action": "regression.start", "level": "smoke"}, [proc(9, "fleet")])
        self.refused(409, {"action": "regression.start", "level": "smoke"}, [proc(9, "regression")])
        # a release gate's regression run is the release's, not a stand-alone run
        self.plan({"action": "regression.start", "level": "smoke"}, [proc(9, "regression", parent=3)])

    def test_regression_start_refuses_a_server_another_driver_holds(self):
        primary = next(s for s in self.profile.servers if s.primary)
        lock = self.logs / f".driver.lock{primary.suffix}"
        lock.mkdir()
        (lock / "owner").write_text(f"{os.getpid()} run-loop\n")
        msg = self.refused(409, {"action": "regression.start", "level": "smoke"})
        self.assertIn(primary.name, msg)
        others = [s.name for s in self.profile.servers if s.name != primary.name]
        self.plan({"action": "regression.start", "level": "smoke", "servers": others})
        # a dead holder's lock is stale: the fleet takes it over
        (lock / "owner").write_text("999999 run-loop\n")
        self.plan({"action": "regression.start", "level": "smoke"})

    def test_regression_stop_signals_only_scanned_drivers(self):
        self.refused(409, {"action": "regression.stop", "pid": 1})
        c = self.plan(
            {"action": "regression.stop", "pid": 1},
            [proc(9, "fleet"), proc(10, "regression"), proc(11, "regression", parent=3), proc(12, "loop")],
        )
        self.assertEqual(c.argv, ["9", "10"])


class FailedStart(unittest.TestCase):
    """A fleet run that exits before it writes its state is shown as that, with its reason."""

    def setUp(self):
        d = Path(tempfile.mkdtemp())
        self.out = d / "fleet.stdout"
        for name, v in (("FLEET_START", d / "fleet" / "start.json"), ("FLEET_OUT", self.out)):
            p = mock.patch.object(control, name, v)
            p.start()
            self.addCleanup(p.stop)

    def start(self, sh):
        cmd = control.Command(
            "regression.start",
            ["/bin/sh", "-c", ": harness.drivers.fleet; " + sh],
            detach=True,
            out=self.out,
            summary="run smoke on lem",
        )
        return control.execute(cmd)

    def wait_failed(self, fleet):
        end = time.time() + 20
        while time.time() < end:
            s = control.failed_start(fleet)
            if s is None or s["status"] != "starting":
                return s
            time.sleep(0.1)
        self.fail("still starting")

    def test_a_run_that_dies_in_setup_after_the_start_was_reported(self):
        self.out.write_text("an older run's last line\n")
        old = {"started": time.time() - 9000}
        r = self.start("echo gathering; sleep 3; echo 'could not refresh the tree' >&2; exit 1")
        self.assertTrue(r["ok"])  # it outlived the 1.5 s look
        s = control.failed_start(old)
        self.assertEqual((s["status"], s["summary"]), ("starting", "run smoke on lem"))
        s = self.wait_failed(old)
        self.assertEqual(s["status"], "failed")
        self.assertEqual(s["reason"], "gathering\ncould not refresh the tree")
        with open(self.out, "a") as f:
            f.write("\n--- 21:09:00 dashboard: run smoke on lem ---\nanother start\n")
        self.assertNotIn("another start", control.failed_start(old)["reason"])
        # the first run ever: no state file at all
        self.assertEqual(control.failed_start(None)["status"], "failed")

    def test_a_run_that_came_up_or_a_later_one_clears_it(self):
        self.start("exit 1")
        self.assertIsNone(control.failed_start({"started": time.time()}))

    def test_a_pid_taken_by_another_program_is_not_the_run(self):
        control.note_start(os.getpid(), "run smoke on lem", 0)
        self.assertEqual(control.failed_start(None)["status"], "failed")

    def test_a_live_run_is_never_called_failed(self):
        control.note_start(os.getpid(), "run smoke on lem", 0)
        no_ps = subprocess.TimeoutExpired("ps", 5)
        with mock.patch.object(control.subprocess, "run", side_effect=no_ps):
            self.assertEqual(control.failed_start(None)["status"], "starting")
        named = subprocess.CompletedProcess([], 0, "/x/python3 -m harness.drivers.fleet smoke\n", "")
        with mock.patch.object(control.subprocess, "run", return_value=named):
            self.assertEqual(control.failed_start(None)["status"], "starting")

    def test_no_record_or_a_broken_one_shows_nothing(self):
        self.assertIsNone(control.failed_start(None))
        control.FLEET_START.parent.mkdir(parents=True)
        for bad in ("", "[]", '{"at": 1}'):
            control.FLEET_START.write_text(bad)
            self.assertIsNone(control.failed_start(None))


class Http(unittest.TestCase):
    """The handler end to end, on loopback, with the runner stubbed."""

    def setUp(self):
        self.ran = []
        self.audit = Path(tempfile.mkdtemp()) / "control.log"
        patches = [
            mock.patch.object(serve, "processes", lambda: ([], 0)),
            mock.patch.object(
                control, "execute", lambda cmd, v=None: self.ran.append(cmd) or {"ok": True, "message": "ran"}
            ),
            mock.patch.object(control, "AUDIT", self.audit),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), serve.Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.host = f"127.0.0.1:{self.srv.server_address[1]}"

    def req(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection(self.host, timeout=10)
        h = {"Host": self.host, "Cookie": COOKIE, **headers}
        c.request(method, path, body=body, headers={k: v for k, v in h.items() if v is not None})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r, data

    def post(self, body, **over):
        h = {
            "Origin": "http://" + self.host,
            "Content-Type": "application/json",
            "X-Harnest-Control": control.TOKEN,
            **over,
        }
        return self.req("POST", "/api/control", json.dumps(body).encode(), **h)

    def test_the_page_gets_the_token_and_the_choices(self):
        r, data = self.req("GET", "/api/control")
        o = json.loads(data)
        self.assertTrue(o["enabled"])
        self.assertEqual(o["token"], control.TOKEN)
        self.assertIn("smoke", o["levels"])
        self.assertEqual(r.getheader("X-Frame-Options"), "DENY")
        self.assertIsNone(r.getheader("Access-Control-Allow-Origin"))

    def test_a_foreign_origin_gets_neither(self):
        r, data = self.req("GET", "/api/control", Origin="http://evil.example")
        self.assertNotIn(control.TOKEN, data.decode())
        r, data = self.req("GET", "/api/control", Host="evil.example")
        self.assertEqual(r.status, 403)

    def test_a_good_post_runs_the_planned_command(self):
        r, data = self.post({"action": "loop.start", "drain": True})
        self.assertEqual(r.status, 200, data)
        self.assertEqual(json.loads(data), {"ok": True, "message": "ran"})
        self.assertEqual(self.ran[0].argv[-1], "start")
        line = json.loads(self.audit.read_text().splitlines()[-1])
        self.assertEqual(line["ask"]["action"], "loop.start")
        self.assertEqual(line["peer"], "127.0.0.1")

    def test_forged_posts_run_nothing(self):
        self.assertEqual(self.post({"action": "loop.start"}, **{"X-Harnest-Control": None})[0].status, 403)
        self.assertEqual(self.post({"action": "loop.start"}, Origin="http://evil.example")[0].status, 403)
        self.assertEqual(self.post({"action": "loop.start"}, **{"Content-Type": "text/plain"})[0].status, 415)
        self.assertEqual(self.post({"action": "loop.start"}, Host="evil.example")[0].status, 403)
        r, _ = self.req(
            "POST",
            "/api/control",
            b"x" * (control.MAX_BODY + 1),
            Origin="http://" + self.host,
            **{"Content-Type": "application/json", "X-Harnest-Control": control.TOKEN},
        )
        self.assertEqual(r.status, 413)
        self.assertEqual(self.ran, [])
        self.assertTrue(all("refused" in json.loads(l)["result"] for l in self.audit.read_text().splitlines()[1:]))

    def test_locked_without_the_cookie(self):
        r, data = self.req("GET", "/api/control", Cookie=None)
        o = json.loads(data)
        self.assertEqual((o["enabled"], o["locked"]), (False, True))
        self.assertNotIn(control.TOKEN, data.decode())
        self.assertEqual(self.post({"action": "loop.start"}, Cookie=None)[0].status, 403)
        self.assertEqual(self.ran, [])

    def test_the_unlock_link_sets_the_cookie(self):
        r, _ = self.req("GET", "/unlock?key=" + control.key(), Cookie=None)
        self.assertEqual(r.status, 303)
        self.assertEqual(r.getheader("Location"), "/")
        cookie = r.getheader("Set-Cookie")
        self.assertTrue(cookie.startswith(COOKIE + ";"))
        for attr in ("HttpOnly", "SameSite=Strict", "Path=/"):
            self.assertIn(attr, cookie)

    def test_a_wrong_or_foreign_unlock_sets_nothing(self):
        r, _ = self.req("GET", "/unlock?key=" + "x" * 43, Cookie=None)
        self.assertEqual(r.status, 403)
        self.assertIsNone(r.getheader("Set-Cookie"))
        r, _ = self.req("GET", "/unlock?key=" + control.key(), Cookie=None, Host="mac.local:8780")
        self.assertEqual(r.status, 403)
        self.assertIsNone(r.getheader("Set-Cookie"))

    def test_no_cors_preflight_is_answered(self):
        r, _ = self.req("OPTIONS", "/api/control", Origin="http://evil.example")
        self.assertNotEqual(r.status, 200)
        self.assertIsNone(r.getheader("Access-Control-Allow-Origin"))

    def test_the_script_is_served(self):
        r, data = self.req("GET", "/control.js")
        self.assertEqual(r.status, 200)
        self.assertIn(b"/api/control", data)

    def test_the_shared_files_are_served_and_nothing_else_by_name(self):
        for path, ctype, needle in (("/ui.js", "text/javascript", b"const UI"), ("/ui.css", "text/css", b"#control")):
            r, data = self.req("GET", path)
            self.assertEqual(r.status, 200, path)
            self.assertTrue(r.getheader("Content-Type").startswith(ctype), path)
            self.assertIn(needle, data)
        for path in ("/serve.py", "/control.py", "/ui.js/../serve.py", "/index.html"):
            r, _ = self.req("GET", path)
            self.assertEqual(r.status, 404, path)


if __name__ == "__main__":
    unittest.main()
