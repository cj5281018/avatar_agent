"""Start the localhost Avatar demo. Requires Python 3.9+ and Docker Compose."""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import subprocess
import time
from pathlib import Path
from urllib import error, parse, request

ROOT = Path(__file__).resolve().parents[1]
ACCOUNTS = {"manager@example.test": "admin", "bob@example.test": "bob"}
PASSWORD = "admin123456"
SERVICES = ("web", "connector-manager", "filesystem-connector", "gateway", "hr")
DEFAULT_EMBEDDING_MODEL = "BAAI/bge-small-zh-v1.5"


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def default_project_name(root: Path) -> str:
    slug = re.sub(r"[^a-z0-9-]+", "-", root.name.lower()).strip("-")
    return "avatar2-demo-" + (slug or "local")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default=default_project_name(ROOT), help="Compose project and image prefix")
    parser.add_argument("--web-port", default=8300, type=int)
    parser.add_argument("--hr-port", default=8892, type=int)
    parser.add_argument("--local-embeddings", action="store_true", help="Start the local Chinese TEI service")
    args = parser.parse_args(argv)
    if args.web_port == args.hr_port or not all(1 <= n <= 65535 for n in (args.web_port, args.hr_port)):
        parser.error("Choose two different TCP ports")
    return args


def compose_plan(args, env_file: Path):
    compose = ["docker", "compose", "-p", args.project, "--env-file", str(env_file), "-f",
               "docker/docker-compose.yml", "-f", "docker/avatar2.compose.yaml", "--profile", "filesystem"]
    if args.local_embeddings:
        return compose + ["--profile", "local-embeddings"], (*SERVICES, "embeddings")
    return compose, SERVICES


def main():
    args = parse_args()
    os.chdir(ROOT)
    env_file = ROOT / ".env.demo"
    if not env_file.exists():
        template = (ROOT / ".env.example").read_text(encoding="utf-8")
        keys = set("DATABASE_PASSWORD ENCRYPTION_KEY ENCRYPTION_SALT AVATAR2_INTERNAL_TOKEN AVATAR2_BINDING_KEY AGENT_TRACE_SEAL_KEY".split())
        import base64
        lines = []
        for line in template.splitlines():
            key = line.partition("=")[0]
            if key in keys:
                line = key + "=" + base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
            lines.append(line)
        with env_file.open("x", encoding="utf-8") as output:
            output.write("\n".join(lines) + "\n")
    base = f"http://localhost:{args.web_port}"
    hr_url = f"http://localhost:{args.hr_port}"
    env = os.environ.copy()
    settings = {}
    # Keep .env.demo values isolated, with explicit overrides for TEI downloads.
    for line in env_file.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.startswith("#"):
            key, _, value = line.partition("=")
            if key in {"HF_ENDPOINT", "EMBEDDING_MODEL", "LOCAL_EMBEDDINGS_PORT"}:
                settings[key] = value.split(" #", 1)[0].strip().strip(chr(34) + chr(39))
            if key not in {"HF_ENDPOINT", "EMBEDDING_MODEL"}:
                env.pop(key, None)
    env.update(AVATAR2_IMAGE_PREFIX=args.project, APP_URL=base, AVATAR2_WEB_PORT=str(args.web_port), AVATAR2_HR_PORT=str(args.hr_port),
               AVATAR2_HR_WEB_URL=hr_url)
    if args.local_embeddings and not (env.get("HF_ENDPOINT") or settings.get("HF_ENDPOINT")):
        env["HF_ENDPOINT"] = "https://huggingface.co"
    compose, services = compose_plan(args, env_file)

    def run(*args, data=None, capture=False):
        result = subprocess.run(compose + list(args), input=data, text=True, encoding="utf-8",
                                stdout=subprocess.PIPE if capture else None, env=env, check=True)
        return (result.stdout or "").strip()

    run("config", "--quiet")
    run("up", "-d", "--build", *services)
    for attempt in range(90):
        try:
            with request.urlopen(base + "/login", timeout=3):
                break
        except (OSError, error.URLError):
            if attempt == 89:
                raise SystemExit("Web did not become ready. Check docker compose logs.")
            time.sleep(2)

    def users():
        rows = run("exec", "-T", "postgres", "sh", "-c",
                   'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At',
                   data="SELECT email,id,role FROM users;", capture=True)
        return {email: (uid, role) for email, uid, role in (r.split("|") for r in rows.splitlines())}

    opener = request.build_opener(request.ProxyHandler({}), NoRedirect())
    existing = users()
    if existing.keys() - ACCOUNTS.keys():
        raise SystemExit("Unexpected users in the demo project. Existing accounts were preserved.")
    for email, handle in ACCOUNTS.items():
        if email not in existing:
            form = parse.urlencode(dict(email=email, password=PASSWORD, confirmPassword=PASSWORD)).encode()
            signup = request.Request(base + "/signup", data=form, headers={"Origin": base})
            try:
                opener.open(signup, timeout=20)
            except error.HTTPError as exc:
                if exc.code not in (302, 303):
                    raise
        existing = users()
        if existing[email][1] != ("admin" if handle == "admin" else "user"):
            raise SystemExit("Unexpected demo account role")

    ids = {handle: existing[email][0] for email, handle in ACCOUNTS.items()}
    gateway = ["exec", "-T", "gateway", "python", "-"]
    helper = (ROOT / "scripts/demo_gateway.py").read_text(encoding="utf-8")
    state = run(*gateway, json.dumps(ids), data=helper, capture=True)
    if state == "pair":
        code = run("exec", "-T", "hr", "/opt/avatar-venv/bin/python", "-m", "hr_service", "setup-code", capture=True)
        run(*gateway, json.dumps(ids), data="import os\nos.environ['DEMO_PAIR_CODE']=" + repr(code) + "\n" + helper)
    print(f"工作台：{base}\nHR：{hr_url}")
    print(f"管理员：manager（或 admin）\n员工：bob\n体验密码：{PASSWORD}")
    print("兼容邮箱登录：manager@example.test、bob@example.test")
    if args.local_embeddings:
        model = env.get("EMBEDDING_MODEL", settings.get("EMBEDDING_MODEL")) or DEFAULT_EMBEDDING_MODEL
        port = settings.get("LOCAL_EMBEDDINGS_PORT") or "8001"
        print("系统设置 → 向量模型 → 本地模型（TEI）")
        print(f"API URL：http://embeddings:{port}/v1\n模型：{model}")


if __name__ == "__main__":
    main()
