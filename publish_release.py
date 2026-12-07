"""
Script Auto-Publish ke GitHub (asdofficial/aeroboost)
Otomatis membuat repo jika belum ada, upload VERSION.txt + README.md ke branch main,
serta membuat GitHub Release dan mengunggah AeroBoost.exe.
Token dibaca dari github_token.txt lokal (TIDAK ikut ter-bundle ke .exe).
"""
import base64
import os
import sys
import requests

OWNER = "asdofficial"
REPO_NAME = "aeroboost"
REPO = f"{OWNER}/{REPO_NAME}"
BRANCH = "main"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TOKEN_FILE = os.path.join(BASE_DIR, "github_token.txt")
VERSION_FILE = os.path.join(BASE_DIR, "VERSION.txt")
README_FILE = os.path.join(BASE_DIR, "README.md")
EXE_FILE = os.path.join(BASE_DIR, "dist", "AeroBoost.exe")


def get_token():
    env_tok = os.environ.get("GITHUB_TOKEN", "").strip()
    if env_tok:
        return env_tok
    if os.path.exists(TOKEN_FILE):
        with open(TOKEN_FILE, "r", encoding="utf-8") as f:
            tok = f.read().strip()
        if tok:
            return tok
    print("Error: GITHUB_TOKEN env var atau github_token.txt lokal tidak ditemukan.")
    sys.exit(1)


def ensure_repo_exists(headers):
    r = requests.get(f"https://api.github.com/repos/{REPO}", headers=headers, timeout=15)
    if r.status_code == 200:
        print(f"[OK] Repo {REPO} sudah ada.")
        return
    if r.status_code == 404:
        payload = {
            "name": REPO_NAME,
            "description": "AeroBoost - Portable Safe Game Optimizer & Ultra-Light System HUD for Windows",
            "private": False,
            "auto_init": True,
        }
        r_create = requests.post("https://api.github.com/user/repos", headers=headers, json=payload, timeout=15)
        r_create.raise_for_status()
        print(f"[OK] Repo baru {REPO} berhasil dibuat di GitHub!")
    else:
        r.raise_for_status()


def upload_file_to_repo(headers, local_path, remote_path, commit_msg):
    with open(local_path, "rb") as f:
        raw_bytes = f.read()

    api_url = f"https://api.github.com/repos/{REPO}/contents/{remote_path}"
    r = requests.get(api_url, headers=headers, params={"ref": BRANCH}, timeout=15)
    sha = r.json().get("sha") if r.status_code == 200 else None

    payload = {
        "message": commit_msg,
        "content": base64.b64encode(raw_bytes).decode("ascii"),
        "branch": BRANCH,
    }
    if sha:
        payload["sha"] = sha

    put_r = requests.put(api_url, headers=headers, json=payload, timeout=20)
    put_r.raise_for_status()
    print(f"[OK] {remote_path} berhasil di-upload ke {REPO} ({BRANCH}).")


def create_and_upload_release(headers, ver):
    tag = f"v{ver}"
    rel_api = f"https://api.github.com/repos/{REPO}/releases"

    r_tag = requests.get(f"{rel_api}/tags/{tag}", headers=headers, timeout=15)
    if r_tag.status_code == 200:
        release = r_tag.json()
        print(f"[INFO] Release {tag} sudah ada, memperbarui asset...")
        asset_name = os.path.basename(EXE_FILE)
        for asset in release.get("assets", []):
            if asset.get("name") == asset_name:
                requests.delete(
                    f"{rel_api}/assets/{asset['id']}", headers=headers, timeout=15
                ).raise_for_status()
    else:
        payload = {
            "tag_name": tag,
            "target_commitish": BRANCH,
            "name": f"AeroBoost {tag}",
            "body": (
                f"AeroBoost Portable v{ver}\n\n"
                "- Master Gaming Boost + Auto-Restore on Exit\n"
                "- Dynamic Power Plan Scanner & Selector\n"
                "- Multi-GPU (AMD iGPU & NVIDIA RTX) + Multi-Disk Active Usage %\n"
                "- Multi-Monitor Display Refresh Rate Selector + RTSS FPS Reader\n"
                "- 1-Click Auto-Update via GitHub Releases"
            ),
            "draft": False,
            "prerelease": False,
        }
        r_create = requests.post(rel_api, headers=headers, json=payload, timeout=15)
        r_create.raise_for_status()
        release = r_create.json()
        print(f"[OK] Release {tag} berhasil dibuat.")

    upload_url = release["upload_url"].split("{")[0]
    asset_name = os.path.basename(EXE_FILE)
    size_mb = os.path.getsize(EXE_FILE) / (1024 * 1024)
    print(f"[...] Mengunggah {asset_name} ({size_mb:.1f} MB)...")

    upload_headers = dict(headers)
    upload_headers["Content-Type"] = "application/octet-stream"
    with open(EXE_FILE, "rb") as f:
        r_up = requests.post(
            upload_url,
            headers=upload_headers,
            params={"name": asset_name},
            data=f,
            timeout=300,
        )
    r_up.raise_for_status()
    print(f"[OK] {asset_name} berhasil di-upload ke Release {tag}!")


def main():
    if not os.path.exists(VERSION_FILE) or not os.path.exists(EXE_FILE):
        print("Error: VERSION.txt atau dist/AeroBoost.exe belum ada.")
        sys.exit(1)

    with open(VERSION_FILE, "r", encoding="utf-8") as f:
        ver_content = f.read().strip()
    ver = ver_content.split("|")[0].strip()

    token = get_token()
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
    }

    ensure_repo_exists(headers)
    upload_file_to_repo(headers, VERSION_FILE, "VERSION.txt", f"Release v{ver}")
    if os.path.exists(README_FILE):
        upload_file_to_repo(headers, README_FILE, "README.md", f"Update README for v{ver}")
    create_and_upload_release(headers, ver)
    print(f"\n[SELESAI] AeroBoost v{ver} sudah live di https://github.com/{REPO}")


if __name__ == "__main__":
    main()
