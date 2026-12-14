"""Point the n8n email workflow at the mail server named in .env, and publish it.

    python scripts/configure_email.py [path/to/env-file]

Creates or updates the SMTP credential in n8n, imports the email workflow from
this repository with your From address, publishes it and restarts n8n. Run it
again after changing any SMTP_ value. The password is never printed.
"""
import json
import os
import subprocess
import sys
import tempfile
from email.utils import parseaddr
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
N8N = os.getenv("N8N_CONTAINER", "salon-n8n")
WORKFLOW_ID, SMTP_ID, SMTP_NAME = "salonEmailNotify", "salonSmtp", "Salon SMTP (.env)"


def read_env(path: Path) -> dict:
    values = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and not key.startswith("#"):
            values[key.strip()] = value.strip().strip("\"'")
    return values


def docker(*args, check=True) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=check,
                          env={**os.environ, "MSYS_NO_PATHCONV": "1"})


def import_json(kind: str, data: list) -> None:
    """Hand a JSON file to the n8n CLI and remove both copies afterwards."""
    target = f"/tmp/salon-{kind}.json"
    handle, local = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(data, file)
        os.chmod(local, 0o644)
        docker("cp", local, f"{N8N}:{target}")
        docker("exec", "-u", "root", N8N, "chmod", "644", target)
        docker("exec", N8N, "n8n", f"import:{kind}", f"--input={target}")
    finally:
        os.unlink(local)
        docker("exec", "-u", "root", N8N, "rm", "-f", target, check=False)


def header_credential() -> dict:
    """The API-key credential already chosen for the workflow in this n8n."""
    target = "/tmp/salon-current.json"
    if docker("exec", N8N, "n8n", "export:workflow", f"--id={WORKFLOW_ID}", f"--output={target}",
              check=False).returncode == 0:
        current = json.loads(docker("exec", N8N, "cat", target).stdout)
        for node in current[0]["nodes"]:
            credential = node.get("credentials", {}).get("httpHeaderAuth")
            if credential:
                return credential
    sys.exit("Import n8n/workflows/02-email-notifications.json in n8n once and select your "
             "X-API-Key credential on an HTTP step, then run this again.")


def main() -> None:
    env = read_env(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / ".env")
    missing = [key for key in ("SMTP_HOST", "SMTP_PORT", "SMTP_FROM") if not env.get(key)]
    if missing:
        sys.exit(f"Set these in .env first: {', '.join(missing)}")
    if env.get("SMTP_USER") and not env.get("SMTP_PASSWORD"):
        sys.exit("SMTP_USER is set, so SMTP_PASSWORD is needed too")

    address = parseaddr(env["SMTP_FROM"])[1]
    if "@" not in address or "'" in address:
        sys.exit("SMTP_FROM must be an email address")
    header = header_credential()
    import_json("credentials", [{
        "id": SMTP_ID, "name": SMTP_NAME, "type": "smtp",
        "data": {
            "host": env["SMTP_HOST"], "port": int(env["SMTP_PORT"]),
            "secure": env.get("SMTP_SECURE", "true").lower() == "true",
            "user": env.get("SMTP_USER", ""),
            # Gmail shows app passwords in groups; the spaces are not part of it.
            "password": env.get("SMTP_PASSWORD", "").replace(" ", "")
                        if "gmail" in env["SMTP_HOST"] else env.get("SMTP_PASSWORD", ""),
        },
    }])

    flow = json.loads((ROOT / "n8n/workflows/02-email-notifications.json").read_text(encoding="utf-8"))
    for node in flow["nodes"]:
        credentials = node.get("credentials", {})
        if "httpHeaderAuth" in credentials:
            credentials["httpHeaderAuth"] = header
        if "smtp" in credentials:
            credentials["smtp"] = {"id": SMTP_ID, "name": SMTP_NAME}
            # All salons send from this one address, each under its own name.
            node["parameters"]["fromEmail"] = (
                "={{ '\"' + $('One At A Time').item.json.from_name + '\" <" + address + ">' }}")
    import_json("workflow", [flow])
    docker("exec", N8N, "n8n", "publish:workflow", f"--id={WORKFLOW_ID}")
    docker("restart", N8N)
    print(f"Email workflow published: {env['SMTP_HOST']}:{env['SMTP_PORT']}, from {address}, under each salon's name.")


if __name__ == "__main__":
    main()
