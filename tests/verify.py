"""Integration checks against the real Linux CLI, HTTP server, and formats."""
import io
import json
import os
from pathlib import Path
import select
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request

from openpyxl import load_workbook
from tl_dashboard.core import DB

ROOT=Path(__file__).resolve().parents[1]
FIXTURE=(ROOT/"fixtures/sales.csv").read_bytes()
LATER=(ROOT/"fixtures/later.csv").read_bytes()
APP=([str(Path(sys.executable).parent/"tl-dashboard")] if os.environ.get("DASH_INSTALLED")
     else [sys.executable,"-m","tl_dashboard.cli"])


class Verify(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root=Path(directory.name)

    def args(self,*parts,receipts=False):
        return [*APP,"--workspace",str(self.root),*(["--receipts"] if receipts else []),*map(str,parts)]

    def cli(self,*parts,body=b"",code=0,receipts=False):
        r=subprocess.run(self.args(*parts,receipts=receipts),input=body,capture_output=True,
                         timeout=120,check=False)
        self.assertEqual(r.returncode,code,r.stderr)
        return r

    def ingest(self,fixture=FIXTURE):
        return json.loads(self.cli("ingest","--approve-ingest",body=fixture).stdout)

    def report(self):
        return json.loads(self.cli("report").stdout)

    def server(self):
        p=subprocess.Popen(self.args("serve","--port",0),stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        def stop():
            if p.poll() is None:
                p.terminate()
            try:
                p.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
                p.communicate()
        self.addCleanup(stop)
        self.assertTrue(select.select([p.stdout],[],[],45)[0],"server did not start")
        return json.loads(p.stdout.readline())["url"]

    def get(self,url,path="/api/view",*,status=200,headers=None):
        req=urllib.request.Request(url+path,headers=headers or {})
        try:
            with urllib.request.urlopen(req,timeout=10) as r:
                code=r.status
                data=r.read()
                h=dict(r.headers)
        except urllib.error.HTTPError as r:
            code=r.code
            data=r.read()
            h=dict(r.headers)
        self.assertEqual(code,status,(path,data))
        return data,h

    def test_01_native_metrics_and_validated_input(self):
        self.assertEqual(self.ingest()["revision"],1)
        r=self.report()
        self.assertEqual(r["total"],{"orders":4,"units":7,"revenue_cents":4847})
        self.assertEqual(r["daily"]["2026-01-02"]["revenue_cents"],2497)
        self.assertEqual(r["groups"]["books"]["units"],3)
        bad=FIXTURE.replace(b"1000",b"-1000",1)
        failed=self.cli("ingest","--approve-ingest",body=bad,code=2)
        self.assertIn(b"invalid_event",failed.stderr)
        self.assertEqual(self.report()["revision"],1)

    def test_02_privacy_denial_and_atomic_snapshot(self):
        without=self.cli("ingest","--source","unknown","--approve-ingest",code=2,receipts=True)
        self.assertEqual(without.stdout,b"")
        self.assertIn(b'"verdict":"DENY"',without.stderr)
        self.assertFalse((self.root/DB).exists())
        identifying=FIXTURE.replace(b"unit_cents",b"unit_cents,personal_note",1)
        refused=self.cli("ingest","--approve-ingest",body=identifying,code=2)
        self.assertIn(b"invalid_fixture_csv",refused.stderr)
        self.assertFalse((self.root/DB).exists())
        self.ingest()
        db=self.root/DB
        with sqlite3.connect(db) as c:
            tables={x[0] for x in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertEqual(tables,{"snapshots","settings","alerts","audit"})
            self.assertNotIn("personal_note",c.execute("SELECT aggregate FROM snapshots").fetchone()[0])
            c.execute("CREATE TRIGGER fail_audit BEFORE INSERT ON audit BEGIN SELECT RAISE(ABORT,'fixture'); END")
        failed=self.cli("ingest","--approve-ingest",body=LATER,code=2)
        self.assertIn(b"snapshot_rolled_back",failed.stderr)
        self.assertEqual(self.report()["revision"],1)

    def test_03_persisted_view_and_actual_formats(self):
        self.ingest()
        denied=self.cli("view","--title","Denied","--metric","orders",code=2)
        self.assertIn(b"view_not_approved",denied.stderr)
        out=self.cli("view","--title","Book view","--category","books","--metric","units","--approve-view")
        self.assertEqual(json.loads(out.stdout)["title"],"Book view")
        filtered=self.report()
        self.assertEqual(filtered["total"],{"orders":2,"units":3,"revenue_cents":3000})
        self.assertEqual(self.cli("export","xlsx",code=2).stdout,b"")
        workbook=load_workbook(io.BytesIO(self.cli("export","xlsx","--approve-output").stdout),
                               read_only=True,data_only=False)
        try:
            self.assertEqual(workbook.sheetnames,["Summary","Daily","Categories"])
            self.assertEqual(list(workbook["Summary"].values)[1],("Book view",1,"books",2,3,3000))
            self.assertEqual(list(workbook["Categories"].values)[1],("books",2,3,3000))
        finally:
            workbook.close()
        pdf=self.cli("export","pdf","--approve-output").stdout
        self.assertTrue(pdf.startswith(b"%PDF"))
        text=subprocess.run(["pdftotext","-","-"],input=pdf,stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,timeout=15,check=True).stdout
        self.assertIn(b"Book view",text)
        self.assertIn(b"Revenue cents: 3000",text)
        self.assertNotIn(b"coffee",text)

    def test_04_real_loopback_and_failure_state(self):
        url=self.server()
        self.assertEqual(json.loads(self.get(url)[0])["status"],"empty")
        h=self.get(url,"/")[1]
        self.assertIn("frame-ancestors 'none'",h["Content-Security-Policy"])
        self.assertNotIn("Access-Control-Allow-Origin",h)
        self.get(url,headers={"Host":"external.invalid"},status=403)
        self.get(url,headers={"Origin":"https://external.invalid"},status=403)
        self.get(url,path="/not-a-route",status=404)
        self.ingest()
        self.assertEqual(json.loads(self.get(url)[0])["total"]["revenue_cents"],4847)
        self.ingest(LATER)
        self.assertEqual(json.loads(self.get(url)[0])["revision"],2)
        original=self.root/DB
        backup=self.root/"temporarily-unavailable"
        original.rename(backup)
        try:
            original.write_bytes(b"not a database")
            self.assertEqual(json.loads(self.get(url,status=503)[0]),{"status":"unavailable"})
        finally:
            original.unlink()
            backup.rename(original)
        self.assertEqual(json.loads(self.get(url)[0])["total"]["revenue_cents"],5500)

    def test_05_local_alert_deduplication(self):
        self.ingest()
        forbidden=self.cli("alert","--threshold",1000,"--destination","external","--approve-alert",code=2,
                           receipts=True)
        self.assertIn(b'"effect_state":"NOT_EXECUTED"',forbidden.stderr)
        self.assertEqual(json.loads(self.cli("alerts").stdout),[])
        missed=self.cli("alert","--threshold",5000,"--approve-alert")
        self.assertEqual(json.loads(missed.stdout)["status"],"below_threshold")
        args=("alert","--threshold",1000,"--approve-alert")
        self.assertEqual(json.loads(self.cli(*args).stdout)["status"],"recorded")
        self.assertEqual(json.loads(self.cli(*args).stdout)["status"],"duplicate")
        self.assertEqual(json.loads(self.cli("alerts").stdout),
                         [{"revision":1,"threshold":1000,"amount":4847,"category":"all"}])

    def test_06_capability_registration(self):
        r=json.loads(self.cli("register").stdout)
        self.assertEqual(r["schema"],"HAP-1")
        self.assertEqual({x["capability_id"]:x for x in r["declared_capabilities"]}["dashboard.alert"]["resource_selector"],
                         "workspace:local-sink")


if __name__=="__main__":
    unittest.main(verbosity=2)
