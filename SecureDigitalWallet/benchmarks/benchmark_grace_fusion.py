"""Fit on the prior RTFS errors, then replay GenD against a locked reference-free candidate."""
import hashlib
import json
import math
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
import torch
from scipy.optimize import minimize
from sklearn.model_selection import StratifiedKFold

from forensic_engine import grace_review

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))
from fresh_sampler import (CACHE, digest, dump, fetch_frame, pick, prepare_candidates)
from forensic_engine.detector_spec import GEND_MODEL, GEND_RECOVERY_POLICY, GEND_REVISION


def logit(score):
    p = min(.9999, max(.0001, score / 100))
    return math.log(p/(1-p))


def fit(x, y):
    def loss(weights):
        z = x @ weights[:2] + weights[2]
        return (np.logaddexp(0, z) - y*z).sum() + 2 * (weights[:2] @ weights[:2])
    result = minimize(loss, np.zeros(3), method="L-BFGS-B", bounds=((0,None),(0,None),(None,None)))
    if not result.success:
        raise ValueError(result.message)
    return result.x.tolist()


def flag(clip, grace, weights, boundary=0):
    if clip is None and grace is None:
        return None
    if clip is None:
        return grace >= logit(grace_review.CUTOFF)
    if grace is None:
        return clip >= 59
    return weights[0]*logit(clip)+weights[1]*grace+weights[2] >= boundary


def label(value, truth):
    if value is None:
        return "unscored_swap" if truth == "swap" else "unscored_genuine"
    return ("TP" if value else "FN") if truth == "swap" else ("FP" if value else "TN")


def build_inputs(rows, path, cache=None):
    wanted = {r["sha256"]:r for r in rows}
    if cache and cache.is_file():
        with ZipFile(cache) as archive:
            old_job = json.loads(archive.read("gpu_job/manifest.json"))
            data = {r["candidate_id"]: archive.read("gpu_job/images/"+r["filename"]) for r in old_job["candidates"]}
        assert all(digest(data[r["id"]])==r["sha256"] for r in rows)
        return data
    def get_image(row):
        target = {"id":row["target_id"],"link":row["target_link"],"tags":row["target_tags"]}
        new,data = fetch_frame({"target":target,"path":row["source_path"],"method":row["method"],
                                "donor":row["donor"],"donor_link":row["donor_link"]})
        if new["sha256"] not in wanted or new["sha256"]!=row["sha256"]:
            raise ValueError("Development image changed: "+row["id"])
        return row["id"],data
    with ThreadPoolExecutor(max_workers=10) as pool:
        return dict(pool.map(get_image,rows))


def main():
    if not torch.cuda.is_available() or "T4" not in torch.cuda.get_device_name(0).split():
        raise RuntimeError("Tesla T4 required")
    CACHE.mkdir(exist_ok=True)
    out = Path("comparison")
    out.mkdir(exist_ok=True)
    development = json.loads(Path("development.json").read_bytes())["records"]
    prior_result = json.loads(Path("development-worker.json").read_bytes())
    dev_scores = {r["candidate_id"]:r for r in prior_result["results"]}
    assert prior_result["threshold"]==59 and prior_result["gend_policy"]==GEND_RECOVERY_POLICY
    old = Path(sys.argv[1]) if len(sys.argv)>1 else None
    payloads = build_inputs(development, CACHE, old / "worker-input.zip" if old else None)
    model = grace_review.GraceReview(CACHE / "grace", profile=True)
    dev = []
    for row in development:
        baseline = dev_scores[row["id"]]
        assert baseline["sha256"] == row["sha256"]
        g = model.logit(payloads[row["id"]])
        dev.append({"id":row["id"],"truth":row["truth"],"sha256":row["sha256"],
                    "gend_score":baseline["deepfake_score"],"grace_logit":g})
    dump(out/"development-scores.json",dev)
    scored=[r for r in dev if r["gend_score"] is not None and r["grace_logit"] is not None]
    x=np.asarray([[logit(r["gend_score"]),r["grace_logit"]] for r in scored])
    y=np.asarray([int(r["truth"]=="swap") for r in scored])
    weights=fit(x,y)
    boundary = 0.
    if Path("specificity-budget.json").is_file():
        budget=json.loads(Path("specificity-budget.json").read_bytes())["max_development_false_alarms"]
        if not np.all(np.isfinite(x)) or len(scored)!=len(dev):
            raise ValueError("The specificity budget requires complete development scores")
        genuine=sorted((float(v @ np.asarray(weights[:2]) + weights[2]) for v in x[y==0]),reverse=True)
        if not 0<budget<len(genuine) or genuine[budget-1]==genuine[budget]:
            raise ValueError("The specificity budget must define a unique boundary")
        boundary=(genuine[budget-1]+genuine[budget])/2
    folds=[]
    for train,test in StratifiedKFold(5,shuffle=True,random_state=771).split(x,y):
        w=fit(x[train],y[train])
        for i in test:
            r=scored[i]
            folds.append({"id":r["id"],"truth":r["truth"],"before":label(r["gend_score"]>=59,r["truth"]),
                          "after":label(flag(r["gend_score"],r["grace_logit"],w),r["truth"])})
    work={"weights":weights,"ridge_penalty":2,"training_count":len(scored),"cross_validation":folds,
          "logit_boundary":boundary, "cross_validation_boundary":0,
          "development_manifest_sha256":digest(Path("development.json").read_bytes()),
          "grace_revision":grace_review.REVISION,"grace_weights_sha256":grace_review.WEIGHTS_SHA256,
          "grace_cuda":model.session.get_providers(),"gpu_device":torch.cuda.get_device_name(0),
          "compute_capability":torch.cuda.get_device_capability(),
          "torch":torch.__version__,"cuda":torch.version.cuda,"gpu_log":subprocess.check_output(["nvidia-smi"],text=True)}
    dump(out/"calibration-frozen.json",work)
    print("Frozen calibration",digest((out/"calibration-frozen.json").read_bytes()),weights,flush=True)
    print("Cross-validation", {k:dict(Counter(f[k] for f in folds)) for k in ("before","after")},flush=True)
    exclusions=json.loads(Path("fresh-exclusions.json").read_bytes())
    groups,meta=prepare_candidates(exclusions)
    approximate=json.loads(Path("older-fingerprints.json").read_bytes())
    accepted,rejected=pick(groups,approximate+development)
    if not accepted:
        raise ValueError("No usable holdout")
    rows=[r for r,_ in accepted]
    dump(out/"fresh-manifest.json",{"rows":rows,"upstream_metadata_sha256":meta,"rejected":rejected})
    print("Frozen test",len(rows),digest((out/"fresh-manifest.json").read_bytes()),flush=True)
    job={"job_id":"fresh-grace-comparison","model_name":GEND_MODEL,"model_revision":GEND_REVISION,
         "threshold":59,"gend_policy":GEND_RECOVERY_POLICY,
         "candidates":[{"candidate_id":r["id"],"filename":r["id"]+".png","sha256":r["sha256"]} for r in rows]}
    with ZipFile(CACHE/"fresh-input.zip","w",ZIP_DEFLATED) as zipper:
        zipper.writestr("gpu_job/manifest.json",json.dumps(job))
        for row,data in accepted:
            zipper.writestr("gpu_job/images/"+row["id"]+".png",data)
    gend_cache=old/"model" if old else CACHE/"clip"
    subprocess.run([sys.executable,"-u","-m","scripts.run_gend_gpu_job",str(CACHE/"fresh-input.zip"),
                    "--output",str(out/"raw-baseline.zip"),"--cache",str(gend_cache)],check=True)
    with ZipFile(out/"raw-baseline.zip") as zipper:
        baseline=json.loads(zipper.read("gpu_results/results.json"))
    base={r["candidate_id"]:r for r in baseline["results"]}
    fresh=[]
    for row,data in accepted:
        b=base[row["id"]]
        assert b["sha256"]==row["sha256"]
        fresh.append({"id":row["id"],"truth":row["truth"],"method":row["method"],"sha256":row["sha256"],
                      "gend_score":b["deepfake_score"],"grace_logit":model.logit(data),"landmark_recovery":b["landmark_recovery"]})
    for collection,name in ((dev,"development-replay"),(fresh,"fresh-scores")):
        for r in collection:
            score=r["gend_score"]
            r["before"]=label(None if score is None else score>=59,r["truth"])
            r["after"]=label(flag(score,r["grace_logit"],weights,boundary),r["truth"])
        dump(out/(name+".json"),collection)
        print(name,{k:dict(Counter(r[k] for r in collection)) for k in ("before","after")},flush=True)
    dump(out/"grace-cuda-profile-summary.json",model.finish_profile())


if __name__=="__main__":
    main()
