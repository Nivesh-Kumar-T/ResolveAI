"""Cross-platform Docker-only initialization (Python 3.12+ on the host)."""
import argparse
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCENARIO_ARGS = ["--mode", "quick", "--scenarios", "healthy", "database", "timeout", "latency", "cascade",
                 "--requests", "8", "--phase-seconds", "1", "--seed", "42", "--seed", "73", "--seed", "101"]


def initialize_env(path: Path) -> None:
    if path.exists():
        return
    template = (ROOT / ".env.example").read_text(encoding="utf-8")
    values = {"POSTGRES_PASSWORD": secrets.token_hex(32), "TELEMETRY_API_TOKEN": secrets.token_hex(32),
              "DEMO_TOKEN": secrets.token_hex(32)}
    lines = [f"{line.split('=', 1)[0]}={values[line.split('=', 1)[0]]}"
             if line.split('=', 1)[0] in values else line for line in template.splitlines()]
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
        file.write("\n".join(lines) + "\n")
    print("Created local configuration with generated credentials.", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--project-name", default="resolveai")
    parser.add_argument("--storage-root", type=Path, help="optional separate dataset and artifact workspace")
    parser.add_argument("--full", action="store_true", help="also start the isolated testbed and observability services")
    parser.add_argument("--production", action="store_true", help="apply the production network and authentication overlay")
    parser.add_argument("--public", action="store_true", help="apply production and public read-only overlays")
    args = parser.parse_args()
    env = os.environ.copy()
    if args.storage_root:
        storage = args.storage_root.resolve()
        env["RESOLVEAI_DATA_ROOT"] = str(storage / "data")
        env["RESOLVEAI_ARTIFACT_ROOT"] = str(storage / "artifacts")
    if hasattr(os, "getuid"):
        if os.getuid() == 0:
            parser.error("Run bootstrap as an unprivileged user with Docker access")
        env.setdefault("RESOLVEAI_UID", str(os.getuid()))
        env.setdefault("RESOLVEAI_GID", str(os.getgid()))
    env_file = args.env_file.resolve()
    base = ["docker", "compose", "--env-file", str(env_file), "-p", args.project_name, "-f", "compose.yaml"]
    if args.production or args.public:
        base.extend(["-f", "compose.production.yaml"])
    if args.public:
        base.extend(["-f", "compose.public.yaml"])
    base.extend(["--profile", "local", "--profile", "testbed", "--profile", "demo", "--profile", "tools"])

    def run(*command: str, check: bool = True) -> int:
        return subprocess.run([*base, *command], cwd=ROOT, env=env, check=check).returncode

    try:
        if sys.version_info < (3, 12):
            raise RuntimeError("Python 3.12 or newer is required")
        subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"], check=True)
        subprocess.run(["docker", "compose", "version"], check=True)
        initialize_env(env_file)
        data_root = Path(env.get("RESOLVEAI_DATA_ROOT", str(ROOT / "data/generated")))
        artifact_root = Path(env.get("RESOLVEAI_ARTIFACT_ROOT", str(ROOT / "artifacts")))
        for directory in (data_root / "inference", data_root / "ground-truth", artifact_root / "models",
                          artifact_root / "training", artifact_root / "retrieval", ROOT / "reports/generated"):
            (ROOT / directory).mkdir(parents=True, exist_ok=True)
        config = subprocess.run([*base, "config", "--format", "json"], cwd=ROOT, env=env,
                                check=True, capture_output=True, text=True)
        api_env = json.loads(config.stdout)["services"]["api"]["environment"]
        restricted = api_env["APP_ENV"] == "production" or str(api_env["DASHBOARD_READ_ONLY"]).lower() == "true"
        if args.full and restricted:
            raise RuntimeError("Full testbed startup is available only in local writable mode")
        print("Starting PostgreSQL and Redis; applying migrations.", flush=True)
        run("up", "-d", "--wait", "db", "redis")
        run("run", "--build", "--rm", "--no-deps", "migrate")
        run("build", "trainer", "initialize-knowledge", "frontend")
        trainer = ("run", "--rm", "--no-deps", "trainer")
        print("Verifying existing anomaly model.", flush=True)
        verify = (*trainer, "python", "-m", "app.training_init", "verify")
        status = run(*verify, check=False)
        if status == 3:
            dataset = run(*trainer, "python", "-m", "app.training_init", "dataset", check=False)
            if dataset == 3:
                # Faults are restricted to a local deployment; a production configuration must use existing training data.
                if restricted:
                    raise RuntimeError("Provision a compatible model or training dataset from a local deployment first")
                run("run", "--build", "--rm", "scenario", *SCENARIO_ARGS)
            elif dataset != 0:
                raise RuntimeError("Dataset verification failed")
            run(*trainer, "python", "-m", "app.training_init", "train")
            run(*verify)
        elif status != 0:
            raise RuntimeError("Model verification failed; check the configured artifact version")
        print("Initializing knowledge base and pretrained models.", flush=True)
        run("run", "--rm", "--no-deps", "initialize-knowledge")
        services = ["api", "frontend", "worker", "investigation-worker", "knowledge-worker", "beat"]
        if args.full:
            services.extend(["gateway", "order", "payment", "prometheus", "telemetry-collector", "demo-controller"])
        run("up", "-d", "--wait", "--wait-timeout", "300", *services)
        if not args.full:
            run("stop", "gateway", "order", "payment", "prometheus", "telemetry-collector", "demo-controller", "testbed-db")
        run("exec", "-T", "api", "python", "-c", "from urllib.request import urlopen; assert urlopen('http://127.0.0.1:8000/health/ready', timeout=8).status == 200")
        if args.full:
            run("exec", "-T", "api", "python", "-c", "from urllib.request import urlopen; assert urlopen('http://telemetry-collector:13133/', timeout=8).status == 200")
        run("ps")
        print("Bootstrap complete. Open the dashboard at the configured FRONTEND_PORT (default 3000).", flush=True)
        return 0
    except (OSError, subprocess.CalledProcessError, RuntimeError) as error:
        detail = str(error) if isinstance(error, RuntimeError) else type(error).__name__
        print(f"Bootstrap failed ({detail}). Review the command output above; existing data was preserved.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
