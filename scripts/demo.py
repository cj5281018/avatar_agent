"""Start the localhost Avatar demo. Requires Python 3.9+ and Docker Compose."""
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
DEFAULT_PROJECT = "avatar2-demo-" + (re.sub(r"[^a-z0-9-]+", "-", ROOT.name.lower()).strip("-") or "local")
ACCOUNTS = {"manager@example.test": "admin", "bob@example.test": "bob"}
PASSWORD = "admin123456"
SERVICES = ["web", "connector-manager", "filesystem-connector", "gateway", "hr"]


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default=DEFAULT_PROJECT, help="Compose project and image prefix")
    parser.add_argument("--web-port", default=8300, type=int)
    parser.add_argument("--hr-port", default=8892, type=int)
    args = parser.parse_args()
    if args.web_port == args.hr_port or not all(1 <= n <= 65535 for n in (args.web_port, args.hr_port)):
        parser.error("Choose two different TCP ports")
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
    env = os.environ.copy()
    # Compose shell variables take precedence over the isolated demo file.
    for line in env_file.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.startswith("#"):
            env.pop(line.partition("=")[0], None)
    env.update(AVATAR2_IMAGE_PREFIX=args.project, APP_URL=base, AVATAR2_WEB_PORT=str(args.web_port), AVATAR2_HR_PORT=str(args.hr_port),
               AVATAR2_HR_WEB_URL=f"http://localhost:{args.hr_port}")
    compose = ["docker", "compose", "-p", args.project, "--env-file", str(env_file), "-f",
               "docker/docker-compose.yml", "-f", "docker/avatar2.compose.yaml", "--profile", "filesystem"]

    def run(*args, data=None, capture=False):
        result = subprocess.run(compose + list(args), input=data, text=True, encoding="utf-8",
                                stdout=subprocess.PIPE if capture else None, env=env, check=True)
        return (result.stdout or "").strip()

    run("config", "--quiet")
    run("up", "-d", "--build", *SERVICES)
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
    print(f"Open {base}\nManager: manager@example.test\nEmployee: bob@example.test\nPassword: {PASSWORD}")


if __name__ == "__main__":
    main()
