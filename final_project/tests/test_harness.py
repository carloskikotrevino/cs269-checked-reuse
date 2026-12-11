"""Portable fixture invariants. These tests perform no hosted inference."""
import ast
import json
from pathlib import Path
import os
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from paired import harness, mocks, isolation
from paired.model import digest,jsonl_read,jsonl_write,read_blob
from paired.private_eval import grade
from paired.records import validate


class HarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config=json.loads((ROOT/"configs/synthetic.json").read_text())
        cls.original=ROOT/"examples/synthetic"
        cls.trials=jsonl_read(cls.original,"trials.jsonl")
        cls.actions=jsonl_read(cls.original,"branches.jsonl")
        cls.signals=jsonl_read(cls.original,"diagnostics.jsonl")

    def test_complete_paired_grid_and_schema(self):
        self.assertEqual(validate(self.original),dict(trials=24,diagnostics=24,branches=144,grades=144))
        self.assertEqual(len({t["repository_id"] for t in self.trials}),4)
        self.assertEqual(len({t["task_id"] for t in self.trials}),12)
        self.assertTrue(any(t["initial_origin"]=="fallback" for t in self.trials))
        meta=json.loads((self.original/"collection_metadata.json").read_text())
        self.assertGreaterEqual(meta["end_to_end_wall_seconds"],meta["collection_wall_seconds"])
        self.assertEqual(meta["provider_calls"],0)

    def test_policy_visible_shapes_and_grading_after_seal(self):
        # Runtime code contains no evaluator import/open and runs on an output tree with
        # no private folder. This is an interface check, not OS confinement of Python.
        checks={"private","private_eval","grades.jsonl","private/grades.jsonl","correctness"}
        for module in (harness,mocks):
            tree=ast.parse(Path(module.__file__).read_text())
            words={n.value for n in ast.walk(tree) if isinstance(n,ast.Constant) and isinstance(n.value,str)}
            self.assertFalse(checks & words)
            imports=[n.module or "" for n in ast.walk(tree) if isinstance(n,ast.ImportFrom)]
            self.assertFalse(any("eval" in m for m in imports))
        with TemporaryDirectory() as temp:
            path=Path(temp)
            harness.collect(path,self.config)
            self.assertFalse((path/"private").exists())
            seal=(path/"public_seal.jsonl").read_bytes()
            first=next(t for t in self.trials if t["initial_origin"]=="fallback")
            state=read_blob(path,"states",first["initial_state_hash"])
            self.assertEqual(state["public_history"][-1]["candidate_id"],first["initial_candidate_id"])
            grade(path)
            self.assertEqual((path/"public_seal.jsonl").read_bytes(),seal)
            self.assertEqual(jsonl_read(path,"private/grades.jsonl"),jsonl_read(self.original,"private/grades.jsonl"))

    def test_immutable_fork_and_matched_repair_inputs(self):
        with TemporaryDirectory() as temp:
            folder=Path(temp)/"copy"
            shutil.copytree(self.original,folder)
            tr=self.trials[0]; sig=self.signals[0];task=mocks.task_for(0)
            captured=[]
            def delegated_worker(role, *, payload,timeout):
                captured.append((dict(payload["candidate"]),payload["seed"],payload.get("diagnostic")))
                reply=isolation.invoke(role,payload=payload,timeout=timeout)
                # Mutate the input AFTER it has been copied to the worker.
                payload["candidate"]["negative"]="zero"
                return reply
            with patch.object(harness,"invoke",side_effect=delegated_worker):
                guided=harness.branch(task,tr,"guided",folder,sig)
                blind=harness.branch(task,tr,"blind",folder)
            self.assertEqual(captured[0][0],captured[1][0])
            self.assertEqual(captured[0][1],captured[1][1])
            self.assertIsNone(captured[1][2])
            self.assertEqual(captured[0][2],sig["diagnostic_output"])
            self.assertEqual(captured[1][0],read_blob(folder,"candidates",tr["initial_candidate_id"]))
            self.assertNotIn("diagnostic",blind["worker_receipt"]["input_fields"])
            self.assertIn("diagnostic",guided["worker_receipt"]["input_fields"])
            for key in ("start_state_hash","repair_model","tool_permissions","reserved_units"):
                self.assertEqual(blind[key],guided[key])
            with self.assertRaises(ValueError):
                harness.branch(task,tr,"blind",folder,sig)
            with self.assertRaises(ValueError):
                harness.branch(task,tr,"guided",folder,self.signals[1])

    def test_actions_do_not_read_future_branches_or_grades(self):
        with TemporaryDirectory() as temp:
            f=Path(temp)
            tr=self.trials[0];sig=self.signals[0];task=mocks.task_for(0)
            # Recreate each worker's allowed start view with only the requested snapshot.
            for action in ("guided","blind","restart","larger_initial","deliver","abstain"):
                view=f/action
                key=tr["root_state_hash"] if action in ("restart","larger_initial") else tr["initial_state_hash"]
                store=view/"artifacts/states"
                store.mkdir(parents=True)
                shutil.copyfile(self.original/"artifacts/states"/(key+".json"),store/(key+".json"))
                val=harness.branch(task,tr,action,view,sig if action=="guided" else None)
                expected=next(r for r in self.actions if r["trial_id"]==tr["trial_id"] and r["action"]==action)
                self.assertEqual((val["candidate_id"],val["execution_status"]),(expected["candidate_id"],expected["execution_status"]))

    def test_both_primary_and_fallback_checkpoint_and_worker_environment(self):
        with TemporaryDirectory() as tmp:
            folder=Path(tmp)/"copy";shutil.copytree(self.original,folder)
            run_process=subprocess.run
            launches=[]
            def capture(*args,**kwargs):
                launches.append((dict(kwargs["env"]),list(Path(kwargs["cwd"]).iterdir()),kwargs.get("input","")))
                return run_process(*args,**kwargs)
            with patch.dict(os.environ,{"KIKO_SYNTHETIC_SENTINEL":"do_not_inherit"}),patch("subprocess.run",side_effect=capture):
                for mode in ("primary","fallback"):
                    tr=next(t for t in self.trials if t["initial_origin"]==mode and t["budget"]["units"]==15)
                    task=mocks.task_for(int(tr["task_id"].split("-")[1]))
                    record=harness.branch(task,tr,"blind",folder)
                    self.assertEqual(record["execution_status"],"completed")
                    baseline=read_blob(folder,"candidates",tr["initial_candidate_id"])
                    request=json.loads(launches[-1][2])
                    self.assertEqual(request["candidate"],baseline)
                    self.assertNotIn("diagnostic",request)
                with TemporaryDirectory() as clean:
                    # Exercise the same cleared-environment launcher for evaluation.
                    path=Path(clean)/"ungraded";shutil.copytree(folder,path)
                    (path/"private/grades.jsonl").unlink()
                    isolation.invoke("paired.private_eval",arguments=[str(path)])
            self.assertEqual(len(launches),3)
            self.assertTrue(all(not (set(env)-{"SystemRoot"}) and not listing for env,listing,_ in launches))

    def test_actual_worker_timeout_charges_only_reserved_path(self):
        with TemporaryDirectory() as tmp:
            folder=Path(tmp)/"copy";shutil.copytree(self.original,folder)
            tr=self.trials[0]
            with patch.object(harness,"invoke",side_effect=subprocess.TimeoutExpired("fixture",20)):
                r=harness.branch(mocks.task_for(0),tr,"blind",folder)
            self.assertEqual(r["execution_status"],"timeout")
            self.assertEqual(r["action_cost"]["units"],r["reserved_units"])
            self.assertIsNone(r["candidate_id"])

    def test_budget_and_incremental_cost(self):
        indexed={(r["trial_id"],r["action"]):r for r in self.actions}
        rejected=0
        for tr,diag in zip(self.trials,self.signals):
            for action in harness.ACTIONS:
                br=indexed[(tr["trial_id"],action)]
                fee=br["action_cost"];cost=fee["units"]
                initial=0 if action=="larger_initial" else tr["initial_cost"]["units"]
                observed=diag["diagnostic_cost"]["units"] if action=="guided" else 0
                if br["execution_status"]=="budget_exhausted":
                    self.assertEqual(cost,0);rejected+=1
                self.assertLessEqual(initial+observed+cost,tr["budget"]["units"])
                self.assertEqual(fee["calls"],0)
                if action=="abstain":self.assertEqual(initial,tr["initial_cost"]["units"])
                if action=="restart" and br["execution_status"]=="completed":
                    self.assertEqual(fee["restoration_units"],1)
                    self.assertGreaterEqual(fee["repeated_units"],1)
            self.assertEqual(indexed[(tr["trial_id"],"blind")]["diagnostic_supplied"],False)
        self.assertGreater(rejected,0)

    def test_statuses_and_evaluator_outage(self):
        expected={"completed","invalid_output","abstained","budget_exhausted","infrastructure_failure","timeout"}
        self.assertEqual(set(br["execution_status"] for br in self.actions),expected)
        grades=jsonl_read(self.original,"private/grades.jsonl")
        self.assertTrue(any(g["evaluation_status"]=="infrastructure_failure" and g["correctness"] is None for g in grades))
        self.assertTrue(any(g["correctness"] is False for g in grades))

    def test_label_and_checkpoint_tampering_rejected(self):
        with TemporaryDirectory() as d:
            f=Path(d)/"copy";shutil.copytree(self.original,f)
            tr=self.trials[0]
            original=(f/"trials.jsonl").read_bytes()
            content=jsonl_read(f,"trials.jsonl")
            content[0]["initial_correctness"]=True
            (f/"trials.jsonl").unlink()
            jsonl_write(f,"trials.jsonl",content)
            with self.assertRaisesRegex(ValueError,"unexpected field"):validate(f)
            (f/"trials.jsonl").write_bytes(original)
            blob=f/"artifacts/states"/(tr["initial_state_hash"]+".json")
            blob.write_text("{}")
            with self.assertRaisesRegex(ValueError,"Changed artifact"):validate(f)


if __name__=="__main__":unittest.main()
