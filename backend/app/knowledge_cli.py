"""Import explicitly listed local sources or public GitHub files through the API."""
import argparse
import json
import re
from getpass import getpass
from pathlib import Path, PurePosixPath
from urllib.parse import quote

import httpx2

from app.knowledge_parse import TYPES
from app.settings import Settings

ROOT = Path(__file__).resolve().parents[2]


def github_file(client, repo: str, revision: str, path: str, limit: int) -> tuple[bytes, str]:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) or any(p in (".", "..") for p in repo.split("/")):
        raise ValueError("invalid repository")
    if not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise ValueError("require a full commit SHA")
    if (not path or any(p in ("", ".", "..") for p in path.split("/"))
            or "\\" in path or PurePosixPath(path).suffix.lower() not in TYPES):
        raise ValueError("invalid repository path")
    response = client.get(f"https://api.github.com/repos/{repo}", headers={"Accept": "application/vnd.github+json"})
    response.raise_for_status()
    metadata = response.json()
    if metadata.get("private") is not False or metadata.get("visibility") != "public":
        raise ValueError("repository must be public")
    safe_path = quote(path, safe="/")
    with client.stream("GET", f"https://raw.githubusercontent.com/{repo}/{revision}/{safe_path}") as response:
        response.raise_for_status()
        result = bytearray()
        for block in response.iter_bytes():
            if len(result) + len(block) > limit:
                raise ValueError("file exceeds limit")
            result.extend(block)
    return bytes(result), f"https://github.com/{repo}/blob/{revision}/{safe_path}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=ROOT / "knowledge" / "sources.json")
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--username", help="Account username for a strict-auth workspace")
    args = parser.parse_args()
    settings = Settings()
    sources = json.loads(args.manifest.read_text(encoding="utf-8-sig"))
    if not isinstance(sources, list) or len(sources) > 100:
        raise ValueError("invalid source manifest")
    token = settings.telemetry_api_token
    headers = {"Content-Type": "application/octet-stream"}
    if token and not settings.strict_auth:
        headers["Authorization"] = "Bearer " + token.get_secret_value()
    with httpx2.Client(timeout=30, follow_redirects=False, trust_env=False) as client:
        if settings.strict_auth:
            if not args.username:
                parser.error("Strict authentication requires --username")
            headers["Origin"] = settings.auth_origins[0]
            response = client.post(args.api.rstrip("/") + "/api/v1/auth/login", headers={"Origin": headers["Origin"]},
                json={"username": args.username, "password": getpass("Account password: ")})
            response.raise_for_status()
        for item in sources:
            if "repo" in item:
                payload, url = github_file(client, item["repo"], item["revision"], item["path"], settings.kb_max_upload_bytes)
                filename = PurePosixPath(item["path"]).name
            else:
                root = args.manifest.resolve().parent
                path = (root / item["path"]).resolve()
                if not path.is_relative_to(root) or path.stat().st_size > settings.kb_max_upload_bytes:
                    raise ValueError("local source outside manifest directory or too large")
                payload, url, filename = path.read_bytes(), item.get("source_url"), path.name
                if item.get("canonical_text"):
                    if path.suffix.lower() not in {".md", ".txt", ".html", ".htm", ".json"}:
                        raise ValueError("canonical text requires a text format")
                    payload = payload.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")
            params = dict(source_key=item["source_key"], filename=filename, license=item["license"])
            for field in ("service_name", "document_type"):
                if field in item:
                    params[field] = item[field]
            if url:
                params["source_url"] = url
            response = client.post(args.api.rstrip("/") + "/api/v1/documents", params=params,
                                   content=payload, headers=headers)
            response.raise_for_status()
            print(json.dumps(response.json()), flush=True)


if __name__ == "__main__":
    main()
