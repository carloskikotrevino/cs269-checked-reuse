"""Offline selection is prospective and uses only public feasibility information."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

SCRIPT=Path(__file__).resolve().parents[1]/"scripts/freeze_pilot.py"
SPEC=importlib.util.spec_from_file_location("pilot_selection",SCRIPT)
MODULE=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

class PilotSelection(unittest.TestCase):
    def test_order_invariance_exclusions_and_input_allowlist(self):
        cases=[dict(task_id=f"toy-{i}",repository_id=f"toy/repo-{i%3}",base_commit="1"*40,
                    image_digest="sha256:"+"2"*64,issue_sha256="3"*64,public_tests_sha256="4"*64,
                    eligible=True,reason="") for i in range(12)]
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            reserved=folder/"reserved.json"
            reserved.write_text(json.dumps({"repository_ids":["toy/repo-0"],"task_ids":["toy-2"]}))
            public=folder/"public.jsonl"
            def write(rows):
                public.write_text("".join(json.dumps(r)+"\n" for r in rows))
            write(cases)
            a=MODULE.freeze(public,reserved)
            write(reversed(cases))
            b=MODULE.freeze(public,reserved)
            self.assertEqual(a["tasks"],b["tasks"])
            self.assertEqual(len(a["tasks"]),5)
            self.assertEqual(len({r["repository_id"] for r in a["tasks"]}),2)
            self.assertTrue(all(r["task_id"]!="toy-2" and r["repository_id"]!="toy/repo-0" for r in a["tasks"]))
            write([{**cases[0],"private_grade":True},*cases[1:]])
            with self.assertRaisesRegex(ValueError,"exact public"):
                MODULE.freeze(public,reserved)
