#!/usr/bin/env python3
"""
GitHub-only recovery scanner for calibration-ux/Dashboard.

Scans:
  1. All branches and their current Git trees.
  2. Repository commit history and each commit's tree.
  3. GitHub Actions workflow artifacts (if the API allows access).
  4. Google Sheets links found in index.html, testing only public export endpoints.

It does NOT bypass Google permissions or attempt authenticated Google access.
Optional GitHub token: set GITHUB_TOKEN in the environment to improve API
rate limits and allow artifact downloads where your token has access.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import zipfile
from pathlib import Path
from urllib.parse import urlparse, parse_qs

import requests

OWNER = os.getenv("GITHUB_OWNER", "calibration-ux")
REPO = os.getenv("GITHUB_REPO", "Dashboard")
API = "https://api.github.com"
RAW = "https://raw.githubusercontent.com"
ROOT = Path(__file__).resolve().parent
OUT = ROOT / "recovery_output"
OUT.mkdir(exist_ok=True)

TOKEN = os.getenv("GITHUB_TOKEN", "").strip()
SESSION = requests.Session()
SESSION.headers.update({
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "GitHub-Repository-Recovery-Scanner/1.0",
})
if TOKEN:
    SESSION.headers["Authorization"] = f"Bearer {TOKEN}"

DATA_EXTENSIONS = {
    ".csv", ".tsv", ".xlsx", ".xls", ".xlsm", ".ods",
    ".json", ".zip", ".7z", ".db", ".sqlite", ".pdf"
}
KEYWORDS = (
    "backup", "export", "data", "sheet", "spreadsheet", "calibration",
    "illumination", "scanner", "pqc", "dheena", "report", "archive"
)

def api_get(url, params=None, stream=False):
    r = SESSION.get(url, params=params, timeout=45, stream=stream)
    if r.status_code == 403 and "rate limit" in r.text.lower():
        raise RuntimeError("GitHub API rate limit reached. Set GITHUB_TOKEN and retry.")
    r.raise_for_status()
    return r

def paginated(url, key=None, params=None):
    page = 1
    while True:
        p = dict(params or {})
        p.update({"per_page": 100, "page": page})
        data = api_get(url, p).json()
        if key and isinstance(data, dict):
            items = data.get(key, [])
        else:
            items = data
        if not items:
            break
        yield from items
        if len(items) < 100:
            break
        page += 1

def save_bytes(path: Path, content: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)

def get_repo_metadata():
    return api_get(f"{API}/repos/{OWNER}/{REPO}").json()

def scan_tree(ref, label, findings):
    tree_url = f"{API}/repos/{OWNER}/{REPO}/git/trees/{ref}"
    try:
        payload = api_get(tree_url, {"recursive": "1"}).json()
    except Exception as e:
        print(f"[WARN] Could not read tree {label}: {e}")
        return
    for item in payload.get("tree", []):
        if item.get("type") != "blob":
            continue
        path = item.get("path", "")
        low = path.lower()
        ext = Path(path).suffix.lower()
        if ext in DATA_EXTENSIONS or any(k in low for k in KEYWORDS):
            findings.append({
                "source": label,
                "ref": ref,
                "path": path,
                "sha": item.get("sha"),
                "size": item.get("size"),
                "url": item.get("url"),
            })
    if payload.get("truncated"):
        print(f"[WARN] Git tree truncated for {label}; some entries may be missing.")

def download_blob(finding):
    path = finding["path"]
    # GitHub raw content from the exact commit/ref tree.
    ref = finding["ref"]
    url = f"{RAW}/{OWNER}/{REPO}/{ref}/{path}"
    try:
        r = SESSION.get(url, timeout=60)
        if r.status_code == 200 and r.content:
            save_bytes(OUT / "repository_files" / ref[:12] / path, r.content)
            finding["downloaded"] = True
            return
    except Exception:
        pass
    finding["downloaded"] = False

def scan_history(findings):
    commits = list(paginated(f"{API}/repos/{OWNER}/{REPO}/commits"))
    print(f"[INFO] Commit history entries found: {len(commits)}")
    seen = set()
    for i, commit in enumerate(commits, 1):
        sha = commit["sha"]
        if sha not in seen:
            seen.add(sha)
            scan_tree(sha, f"commit:{sha}", findings)
        if i % 10 == 0:
            print(f"[INFO] Checked {i}/{len(commits)} commits")

def scan_branches(findings):
    branches = list(paginated(f"{API}/repos/{OWNER}/{REPO}/branches"))
    print(f"[INFO] Branches found: {len(branches)}")
    for b in branches:
        scan_tree(b["commit"]["sha"], f"branch:{b['name']}:{b['commit']['sha']}", findings)
    return branches

def scan_workflow_artifacts():
    artifacts = []
    url = f"{API}/repos/{OWNER}/{REPO}/actions/artifacts"
    try:
        artifacts = list(paginated(url, key="artifacts"))
    except requests.HTTPError as e:
        print(f"[INFO] Workflow artifacts are not readable through this API session: {e}")
        return []
    print(f"[INFO] Workflow artifacts found: {len(artifacts)}")
    for item in artifacts:
        name = item.get("name", "artifact")
        aid = item.get("id")
        if item.get("expired"):
            continue
        try:
            # The endpoint redirects to a temporary download URL.
            r = SESSION.get(
                f"{API}/repos/{OWNER}/{REPO}/actions/artifacts/{aid}/zip",
                timeout=60, allow_redirects=True
            )
            r.raise_for_status()
            target = OUT / "workflow_artifacts" / f"{aid}_{Path(name).name}.zip"
            save_bytes(target, r.content)
            try:
                with zipfile.ZipFile(target) as zf:
                    zf.extractall(OUT / "workflow_artifacts" / f"{aid}_{Path(name).stem}")
            except zipfile.BadZipFile:
                print(f"[WARN] Artifact {name} did not return a ZIP.")
            item["downloaded_to"] = str(target.relative_to(ROOT))
        except Exception as e:
            item["download_error"] = str(e)
    return artifacts

def parse_sheet_links(html):
    # Dashboard uses onclick="openSheet('https://docs.google.com/spreadsheets/d/ID/edit...')"
    pattern = r"https://docs\.google\.com/spreadsheets/d/([A-Za-z0-9_-]+)"
    seen = set()
    for sid in re.findall(pattern, html):
        if sid not in seen:
            seen.add(sid)
            yield sid

def test_public_sheet(sid):
    endpoints = {
        "csv_export": f"https://docs.google.com/spreadsheets/d/{sid}/export?format=csv",
        "gviz_csv": f"https://docs.google.com/spreadsheets/d/{sid}/gviz/tq?tqx=out:csv&gid=0",
        "published_csv": f"https://docs.google.com/spreadsheets/d/{sid}/pub?output=csv",
    }
    result = {"spreadsheet_id": sid, "endpoints": {}}
    for name, url in endpoints.items():
        try:
            r = requests.get(url, timeout=30, allow_redirects=True,
                             headers={"User-Agent": "Mozilla/5.0"})
            ctype = r.headers.get("Content-Type", "").lower()
            body = r.content
            text_start = body[:500].decode("utf-8", errors="ignore").lower()
            is_login = ("accounts.google.com" in r.url.lower()
                        or "sign in" in text_start
                        or "signin" in text_start)
            looks_csv = (r.status_code == 200 and not is_login
                         and ("csv" in ctype or b"," in body[:500]
                              or b"\n" in body[:500]))
            entry = {"status": r.status_code, "content_type": ctype,
                     "final_url": r.url, "public_data": bool(looks_csv)}
            if looks_csv and len(body) > 20:
                file_path = OUT / "public_sheets" / f"{sid}.csv"
                save_bytes(file_path, body)
                entry["saved_to"] = str(file_path.relative_to(ROOT))
            result["endpoints"][name] = entry
        except Exception as e:
            result["endpoints"][name] = {"error": str(e)}
    result["publicly_readable"] = any(
        v.get("public_data") for v in result["endpoints"].values()
    )
    return result

def main():
    print(f"[INFO] Scanning public GitHub repository {OWNER}/{REPO}")
    metadata = get_repo_metadata()
    print(f"[INFO] Default branch: {metadata.get('default_branch')}")
    findings = []
    branches = scan_branches(findings)
    scan_history(findings)

    # Download candidate files from each exact branch/commit ref found.
    unique = {}
    for f in findings:
        unique[(f["source"], f["path"])] = f
    findings = list(unique.values())
    print(f"[INFO] Candidate file/path matches: {len(findings)}")
    for f in findings:
        if f["size"] is not None and f["size"] > 100 * 1024 * 1024:
            f["downloaded"] = False
            f["note"] = "Skipped: over 100 MB"
            continue
        download_blob(f)

    artifacts = scan_workflow_artifacts()

    # Get dashboard HTML from the default branch and test its linked sheet exports.
    branch = metadata.get("default_branch", "main")
    html_url = f"{RAW}/{OWNER}/{REPO}/{branch}/index.html"
    sheet_results = []
    try:
        html = requests.get(html_url, timeout=30).text
        ids = list(parse_sheet_links(html))
        print(f"[INFO] Unique Google Sheets IDs found in dashboard: {len(ids)}")
        for n, sid in enumerate(ids, 1):
            print(f"[INFO] Testing public export {n}/{len(ids)}: {sid}")
            sheet_results.append(test_public_sheet(sid))
    except Exception as e:
        print(f"[WARN] Could not retrieve dashboard HTML: {e}")

    report = {
        "repository": f"{OWNER}/{REPO}",
        "default_branch": branch,
        "branches": [{"name": b["name"], "sha": b["commit"]["sha"]} for b in branches],
        "candidate_repository_files": findings,
        "workflow_artifacts": artifacts,
        "google_sheets_public_export_checks": sheet_results,
        "notes": [
            "Only repository contents and publicly accessible exports are retrieved.",
            "Private Google Sheets require explicit Google permission.",
            "GitHub repository authorization does not grant Google Drive access."
        ],
    }
    report_path = OUT / "recovery_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("\n[DONE] Scan finished.")
    print(f"[DONE] Report: {report_path}")
    print(f"[DONE] Output folder: {OUT}")
    print(f"[SUMMARY] Candidate repository files: {len(findings)}")
    print(f"[SUMMARY] Workflow artifacts: {len(artifacts)}")
    print(f"[SUMMARY] Publicly readable sheets: {sum(x['publicly_readable'] for x in sheet_results)}")
    print("[INFO] Review recovery_report.json for exact results.")

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n[STOP] Interrupted by user.")
        sys.exit(130)
    except Exception as exc:
        print(f"[ERROR] {exc}")
        sys.exit(1)
