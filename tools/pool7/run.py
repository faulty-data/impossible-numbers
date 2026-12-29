"""Pool 7 of protocol 2.0: download each open data file of the pool from Harvard Dataverse and run Data Check on it.

No model is called. Each file is checked in a child process with a time and memory limit, then deleted, unless it
holds a flag (kept for the confirming step). Resumable: files already in results.jsonl are not fetched again.

Usage: python run.py <pool.jsonl> <work dir> [--workers 3]
"""
import argparse, json, os, queue, resource, shutil, subprocess, sys, threading, time, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent.parent / "src"
AGENT = "table-check-data/0.2"
MAX_BYTES = 50 * 1024 * 1024
READABLE = {".dta", ".csv", ".tsv", ".tab", ".xlsx"}
BY_FORMAT = {"stata": ".dta", "csv": ".csv", "tsv": ".tsv", "xlsx": ".xlsx", "tab": ".tab"}
TIMEOUT = 600
MEMORY = 6 * 1024 ** 3
_lock = threading.Lock()
_last = [0.0]


def plan(pool_path):
    """(dataset, file, extension) in pool order; datasets with terms of use or access are skipped and counted."""
    jobs, skipped_terms = [], 0
    for line in open(pool_path, encoding="utf-8"):
        d = json.loads(line)
        if d.get("terms_of_use") or d.get("terms_of_access"):
            skipped_terms += 1
            continue
        for f in d["files"]:
            name = f["name"] or ""
            ext = os.path.splitext(name)[1].lower()
            if f.get("ingested"):
                ext = BY_FORMAT.get(f.get("format"), ext)
            if ext not in READABLE or (f.get("bytes") or 0) > MAX_BYTES:
                continue
            jobs.append((d, f, ext))
    return jobs, skipped_terms


def fetch(file_id, ingested, dest):
    why = _fetch(file_id, ingested, dest)
    if why == "http_400" and ingested:  # no original kept for this file: the file as stored
        why = _fetch(file_id, False, dest)
    return why


def _fetch(file_id, ingested, dest):
    url = f"https://dataverse.harvard.edu/api/access/datafile/{file_id}" + ("?format=original" if ingested else "")
    for pause in (0, 10, 30, 90):
        time.sleep(pause)
        with _lock:
            wait = _last[0] + 1.0 - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            _last[0] = time.monotonic()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": AGENT})
            with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as out:
                got = 0
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    got += len(chunk)
                    if got > MAX_BYTES:
                        return "too_large"
                    out.write(chunk)
            return None
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404):
                return f"http_{e.code}"
        except Exception:
            pass
    return "download_failed"


def limits():
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))


def check(path, name, out):
    try:
        p = subprocess.run([sys.executable, "-I", str(HERE / "check_one.py"), str(SRC), str(path), name, str(out)],
                           preexec_fn=limits, timeout=TIMEOUT, capture_output=True)
        if p.returncode != 0:
            return {"skipped": "check_failed", "error": p.stderr.decode("utf-8", "replace")[-300:]}
        return json.loads(Path(out).read_text(encoding="utf-8"))
    except subprocess.TimeoutExpired:
        return {"skipped": "check_timeout"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pool")
    ap.add_argument("work")
    ap.add_argument("--workers", type=int, default=3)
    a = ap.parse_args()
    work = Path(a.work)
    (work / "files").mkdir(parents=True, exist_ok=True)
    (work / "kept").mkdir(exist_ok=True)
    results = work / "results.jsonl"
    done = set()
    if results.exists():
        for line in open(results, encoding="utf-8"):
            done.add(json.loads(line)["file_id"])
    jobs, skipped_terms = plan(a.pool)
    todo = [j for j in jobs if j[1]["id"] not in done]
    status = {"started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "files_planned": len(jobs),
              "datasets_skipped_terms": skipped_terms, "already_done": len(done)}
    (work / "plan.json").write_text(json.dumps(status, indent=1), encoding="utf-8")
    q = queue.Queue(maxsize=a.workers * 2)
    out_lock = threading.Lock()

    def downloader():
        for d, f, ext in todo:
            dest = work / "files" / f"{f['id']}{ext}"
            why = fetch(f["id"], f.get("ingested"), dest)
            q.put((d, f, ext, dest, why))
        for _ in range(a.workers):
            q.put(None)

    def worker():
        while True:
            item = q.get()
            if item is None:
                return
            d, f, ext, dest, why = item
            name = os.path.splitext(f["name"] or "file")[0] + ext
            rec = {"rank": d["rank"], "dataset_doi": d["dataset_doi"], "paper_doi": d["paper_doi"], "us": d["us"],
                   "file_id": f["id"], "name": name, "retrieved": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            if why:
                rec["result"] = {"skipped": why}
            else:
                rec["bytes"] = dest.stat().st_size
                rec["result"] = check(dest, name, work / "files" / f"{f['id']}.json")
                res = rec["result"]
                hit = (any(m["outcome"] == "flagged" for m in res.get("matches", []))
                       or any(s.get("flagged") for s in res.get("duplicates", [])))
                if hit:
                    shutil.copy2(dest, work / "kept" / f"{f['id']}{ext}")
                rec["flagged"] = hit
            for p in (dest, work / "files" / f"{f['id']}.json"):
                try:
                    p.unlink()
                except FileNotFoundError:
                    pass
            with out_lock, open(results, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec) + "\n")

    threads = [threading.Thread(target=downloader)] + [threading.Thread(target=worker) for _ in range(a.workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    (work / "finished").write_text(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), encoding="utf-8")


if __name__ == "__main__":
    main()
