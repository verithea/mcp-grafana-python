#!/usr/bin/env python3
"""Проверка нового релиза grafana/mcp-grafana и отчёт о расхождении с портом.

Что делает:
1. Спрашивает GitHub API последний релиз.
2. Если тег уже в pipeline/upstream_lock.json — сообщает «изменений нет».
3. Иначе скачивает linux-amd64 архив релиза, сверяет sha256, снимает
   инвентарь инструментов (полный и по умолчанию) и сравнивает с контрактами.
4. Пишет отчёт pipeline/reports/upstream-<tag>.md и (по флагу) заводит issue.
5. --update-lock фиксирует проверенный тег.

Пример:
    python3 pipeline/check_upstream.py --update-lock
    python3 pipeline/check_upstream.py --binary /tmp/mcp-grafana-2.7.0 --tag v2.7.0
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LOCK = os.path.join(HERE, "upstream_lock.json")  # переопределяется --lock
REPORTS = os.path.join(HERE, "reports")
API = "https://api.github.com/repos/grafana/mcp-grafana"

sys.path.insert(0, HERE)
from _paths import product_dir  # noqa: E402

PRODUCT = product_dir(ROOT)
sys.path.insert(0, PRODUCT)


def api_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "mcpg-pipeline"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def latest_release() -> dict:
    return api_json(f"{API}/releases/latest")


def download_asset(rel: dict) -> tuple[str, str]:
    """Скачать linux-amd64 архив. Возвращает (путь к бинарнику, sha256 архива)."""
    asset = next((a for a in rel.get("assets", [])
                  if "Linux_x86_64" in a["name"] and a["name"].endswith(".tar.gz")), None)
    if asset is None:
        raise SystemExit("в релизе нет архива Linux_x86_64.tar.gz")
    tmp = tempfile.mkdtemp(prefix="mcpgrafana-")
    arch = os.path.join(tmp, asset["name"])
    req = urllib.request.Request(asset["browser_download_url"], headers={"User-Agent": "mcpg-pipeline"})
    digest = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=120) as r, open(arch, "wb") as fh:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            digest.update(chunk)
            fh.write(chunk)
    sha = digest.hexdigest()
    with tarfile.open(arch) as tf:
        tf.extractall(tmp)
    binary = next(os.path.join(tmp, n) for n in os.listdir(tmp)
                  if n not in (asset["name"],) and os.path.isfile(os.path.join(tmp, n)))
    os.chmod(binary, 0o755)
    return binary, sha


def create_issue(tag: str, body: str, repo: str, token: str, gitea_url: str) -> str:
    payload = json.dumps({"title": f"Апстрим mcp-grafana {tag}: требуется обновление порта",
                          "body": body}).encode()
    req = urllib.request.Request(f"{gitea_url.rstrip('/')}/api/v1/repos/{repo}/issues",
                                 data=payload, method="POST",
                                 headers={"Authorization": f"token {token}",
                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r).get("html_url", "")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", help="готовый бинарник (без скачивания)")
    ap.add_argument("--tag", help="тег для отчёта, если бинарник задан вручную")
    ap.add_argument("--update-lock", action="store_true")
    ap.add_argument("--create-issue", action="store_true")
    ap.add_argument("--gitea-repo", default="", help="owner/repo на Gitea (для --create-issue)")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--lock", default=LOCK, help="файл состояния (по умолчанию pipeline/upstream_lock.json)")
    ap.add_argument("--report-dir", default=REPORTS, help="куда писать отчёты")
    a = ap.parse_args()

    lock_path = a.lock
    lock = json.load(open(lock_path, encoding="utf-8")) if os.path.exists(lock_path) else {}
    sha = ""
    if a.binary:
        tag = a.tag or "manual"
        binary = a.binary
    else:
        rel = latest_release()
        tag = rel["tag_name"]
        if lock.get("latest_checked") == tag and not a.force:
            print(f"upstream: {tag} уже проверен, изменений нет")
            return 0
        binary, sha = download_asset(rel)

    from inventory_go import CATEGORIES, inventory  # noqa: PLC0415
    full = inventory(binary, CATEGORIES)
    default = inventory(binary, None)
    doc = {"count": len(full), "categories": CATEGORIES, "tools": full}
    tmp = os.path.join(tempfile.gettempdir(), f"go_tools_{tag}.json")
    json.dump(doc, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    diff_proc = subprocess.run(
        [sys.executable, os.path.join(HERE, "diff_upstream.py"), "--go", tmp,
         "--product", PRODUCT, "--tag", tag,
         "--format", "json"],
        capture_output=True, text=True)
    if diff_proc.returncode not in (0, 10):
        sys.stderr.write(diff_proc.stderr)
        return 2
    d = json.loads(diff_proc.stdout)
    d["default_count"] = len(default)
    d["full_count"] = len(full)
    d["sha256"] = sha or lock.get("asset", {}).get("sha256", "")

    os.makedirs(a.report_dir, exist_ok=True)
    report = os.path.join(a.report_dir, f"upstream-{tag}.md")
    md_proc = subprocess.run(
        [sys.executable, os.path.join(HERE, "diff_upstream.py"), "--go", tmp,
         "--product", PRODUCT, "--tag", tag, "--format", "md"],
        capture_output=True, text=True)
    if md_proc.returncode not in (0, 10):
        sys.stderr.write(md_proc.stderr)
        return 2
    md = md_proc.stdout
    head = (f"## Сводка\n\n"
            f"- Тег: `{tag}`\n"
            f"- Инструментов в Go: полный набор {len(full)}, по умолчанию {len(default)}\n"
            f"- В порте: {d['our_count']}\n"
            f"- Архив: sha256 `{d['sha256'] or '—'}`\n\n")
    open(report, "w", encoding="utf-8").write(head + md)

    changes = len(d["new"]) + len(d["removed"]) + len(d["schema_diffs"]) + len(d["access_diffs"])
    print(f"upstream {tag}: новых {len(d['new'])}, схем {len(d['schema_diffs'])}, "
          f"read/write {len(d['access_diffs'])}; отчёт {report}")

    if a.create_issue and changes:
        gitea_url = os.environ.get("GITEA_URL", "").rstrip("/")
        token = os.environ.get("GITEA_TOKEN", "")
        token_file = os.environ.get("GITEA_TOKEN_FILE", "")
        if not token and token_file and os.path.exists(token_file):
            token = open(token_file, encoding="utf-8").read().strip()
        if not (gitea_url and token and a.gitea_repo):
            sys.stderr.write(
                "--create-issue: нужны GITEA_URL, GITEA_TOKEN (или GITEA_TOKEN_FILE) "
                "и --gitea-repo\n")
        else:
            url = create_issue(tag, open(report, encoding="utf-8").read(), a.gitea_repo,
                               token, gitea_url)
            print(f"issue: {url}")

    if a.update_lock:
        lock.update({
            "latest_checked": tag,
            "latest_checked_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
            "asset": {"name": f"mcp-grafana_{tag}", "sha256": d["sha256"]},
            "go_tools_full": len(full),
            "go_tools_default": len(default),
            "new_tools": len(d["new"]),
            "schema_diffs": len(d["schema_diffs"]),
            "report": os.path.relpath(report, ROOT),
        })
        os.makedirs(os.path.dirname(os.path.abspath(lock_path)), exist_ok=True)
        json.dump(lock, open(lock_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        open(lock_path, "a", encoding="utf-8").write("\n")
        print(f"lock обновлён: {tag}")
    return 10 if changes else 0


if __name__ == "__main__":
    sys.exit(main())
