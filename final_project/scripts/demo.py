"""Run the trusted synthetic workflow and grade it in a new subprocess."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter, process_time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from paired.harness import collect
from paired.isolation import invoke
from paired.model import bytes_of,jsonl_read
from paired.records import validate


def run(destination):
    destination=destination.resolve()
    config=json.loads((ROOT/"configs/synthetic.json").read_text())
    if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
        raise FileExistsError("Use a new or empty output directory")
    destination.parent.mkdir(parents=True,exist_ok=True)
    # Grade and validate in scratch. A collector/evaluator crash cannot publish a partial run.
    with TemporaryDirectory(dir=destination.parent) as scratch:
        folder=Path(scratch)/"collection"
        wall,cpu=perf_counter(),process_time()
        n=collect(folder,config)
        collection_wall=perf_counter()-wall
        worker_cpu=sum(r["worker_receipt"]["child_cpu_seconds"] for r in jsonl_read(folder,"branches.jsonl")
                       if r["worker_receipt"] is not None)
        collection_cpu=process_time()-cpu+worker_cpu
        private_timing=invoke("paired.private_eval",arguments=[str(folder)],timeout=30)
        metadata={"synthetic":True,"trial_count":n,"collection_wall_seconds":collection_wall,
                  "collection_cpu_seconds":collection_cpu,"end_to_end_wall_seconds":perf_counter()-wall,
                  "provider_calls":0,**private_timing}
        (folder/"collection_metadata.json").write_bytes(bytes_of(metadata))
        validate(folder)
        if destination.exists():destination.rmdir()
        folder.rename(destination)
    return n,private_timing["branch_count"]


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True,help="new or empty output directory")
    opts=parser.parse_args()
    n,branches=run(opts.out)
    print(f"{n} synthetic trial checkpoints, {branches} paired branch records. No provider calls. Output in {opts.out}")
