"""Build a current-commit source archive with a verifiable release manifest."""

import argparse
import hashlib
import io
import json
import platform
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ARCHIVE_PATHS = (
    ".gitignore", "README.md", "agent.md", "requirements-django.txt", "requirements.txt",
    "manage.py", "finance_site", "contacts", "operations", "delivery", "frontend",
    "guide", "run.py", "src", "tests",
)
PAGES = (
    "/", "/organization/", "/projects/", "/budgets/", "/timesheets/", "/costs/", "/reports/",
    "/monthly/", "/system/", "/final-accounts/", "/contact/", "/guide/",
    "/requirements/", "/iterations/", "/workflow-templates/", "/delivery-audit/",
)


def git(*args, text=True):
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=text).stdout


def file_hash_from_commit(commit, path):
    try:
        data = git("show", f"{commit}:{path}", text=False)
    except subprocess.CalledProcessError:
        return None
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", default="HEAD", help="Git commit to package (default: HEAD)")
    parser.add_argument("--output", help="Output zip path (default: dist/WDERP-source-<short>.zip)")
    args = parser.parse_args()
    commit = git("rev-parse", "--verify", args.commit).strip()
    short = commit[:7]
    output = Path(args.output) if args.output else ROOT / "dist" / f"WDERP-source-{short}.zip"
    output.parent.mkdir(parents=True, exist_ok=True)
    archive_bytes = git("archive", "--format=zip", f"--prefix=erp-finance-{short}/", commit, *ARCHIVE_PATHS, text=False)
    manifest = {
        "git_commit": commit,
        "built_at": datetime.now(timezone.utc).isoformat(),
        "python_version": platform.python_version(),
        "node_version": shutil.which("node") and subprocess.run(
            ["node", "--version"], check=False, capture_output=True, text=True).stdout.strip() or "",
        "package_lock_sha256": {
            "frontend/package-lock.json": file_hash_from_commit(commit, "frontend/package-lock.json"),
            "guide/package-lock.json": file_hash_from_commit(commit, "guide/package-lock.json"),
        },
        "migrations": {
            "operations": sorted(
                Path(name).name for name in git("ls-tree", "-r", "--name-only", commit, "operations/migrations").splitlines()
                if Path(name).name != "__init__.py" and name.endswith(".py")
            ),
            "delivery": sorted(
                Path(name).name for name in git("ls-tree", "-r", "--name-only", commit, "delivery/migrations").splitlines()
                if Path(name).name != "__init__.py" and name.endswith(".py")
            ),
        },
        "pages": list(PAGES),
    }
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as source, zipfile.ZipFile(
            output, "w", compression=zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            target.writestr(info, source.read(info.filename))
        root_name = f"erp-finance-{short}/"
        target.writestr(root_name + "SOURCE-MANIFEST.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_name(output.name + ".sha256").write_text(f"{digest}  {output.name}\n", encoding="utf-8")
    print(json.dumps({"archive": str(output), "sha256": digest, "manifest": manifest}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
