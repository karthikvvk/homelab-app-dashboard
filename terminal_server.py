"""
Generic Restricted Terminal API.

Accepts a command string, tokenizes it with shlex, and executes argv directly
with shell=False. No command profiles or per-command registry are used.

SECURITY NOTE:
This is a deny-list based administrative executor, not a secure sandbox.
Run it as a dedicated non-root account, bind it to loopback, keep the bearer
token private, and understand that any permitted executable can still have
powerful behavior. Docker group membership is effectively root-equivalent.
"""
import os
import re
import secrets
import shlex
import subprocess
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"


def load_env_values(path: Path = ENV_FILE) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    try:
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line[len("export "):].strip()
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            if key:
                values[key] = value
    except OSError:
        pass
    return values


ENV_VALUES = load_env_values()

DEFAULT_TIMEOUT = int(ENV_VALUES.get("TERMINAL_COMMAND_TIMEOUT", "120"))
MAX_TIMEOUT = int(ENV_VALUES.get("TERMINAL_MAX_TIMEOUT", "300"))
MAX_COMMAND_LENGTH = 4096

app = FastAPI(title="Restricted Terminal API", docs_url=None, redoc_url=None)


# Defense-in-depth deny rules. These reject common privilege, deletion,
# shell-composition, filesystem, and host-control operations.
# This is not exhaustive; see README security notes.
DENY_PATTERNS = [
    r"(?i)(^|/)sudo$",
    r"(?i)(^|/)su$",
    r"(?i)(^|/)doas$",
    r"(?i)(^|/)(rm|rmdir|shred)$",
    r"(?i)(^|/)(chmod|chown|chgrp|setfacl|setcap|getcap)$",
    r"(?i)(^|/)(useradd|userdel|usermod|groupadd|groupdel|passwd)$",
    r"(?i)(^|/)(mount|umount|mkfs(?:\\.[a-z0-9]+)?|fdisk|parted|wipefs|dd)$",
    r"(?i)(^|/)(iptables|ip6tables|nft|firewall-cmd)$",
    r"(?i)(^|/)(systemctl|service|shutdown|reboot|halt|poweroff|init)$",
    r"(?i)(^|/)(kill|killall|pkill)$",
    r"(?i)(^|/)(bash|sh|zsh|fish|dash|busybox)$",
    r"(?i)(^|/)(nc|netcat|ncat|socat|telnet)$",
    r"(?i)(^|/)(crontab|at)$",
    r"(?i)(^|/)(visudo|vipw|vigr)$",
    r"(?i)(^|/)(python(?:[0-9.]*)?|perl|ruby|php)$",
]

# Dangerous flags/options are blocked even when attached to an otherwise
# allowed executable. Keep this list conservative and review it for your host.
DENY_ARGUMENT_PATTERNS = [
    r"(?i)^--privileged$",
    r"(?i)^--cap-add(?:=.*)?$",
    r"(?i)^--cap-drop(?:=.*)?$",
    r"(?i)^--device(?:=.*)?$",
    r"(?i)^--pid=host$",
    r"(?i)^--network=host$",
    r"(?i)^--mount(?:=.*)?$",
    r"(?i)^-v$",
    r"(?i)^--volume(?:=.*)?$",
    r"(?i)^--security-opt(?:=.*)?$",
    r"(?i)^--user(?:=.*)?$",
    r"(?i)^-c$",
    r"(?i)^--command$",
    r"(?i)^--eval$",
    r"(?i)^--execute$",
    r"(?i)^--preserve-root$",
    r"(?i)^--no-preserve-root$",
]

DENY = [re.compile(pattern) for pattern in DENY_PATTERNS]
DENY_ARGS = [re.compile(pattern) for pattern in DENY_ARGUMENT_PATTERNS]


class ExecuteRequest(BaseModel):
    command: str = Field(min_length=1, max_length=MAX_COMMAND_LENGTH)
    timeout: Optional[int] = Field(default=None, ge=1, le=MAX_TIMEOUT)


def authorize(authorization: Optional[str]):
    token = load_env_values().get("TERMINAL_API_TOKEN", "").strip()
    if not token:
        raise HTTPException(503, "TERMINAL_API_TOKEN is not configured in .env")
    supplied = (authorization or "").removeprefix("Bearer ").strip()
    if not secrets.compare_digest(supplied, token):
        raise HTTPException(401, "Unauthorized")


def validate_command(command: str) -> list[str]:
    if not command or not command.strip():
        raise HTTPException(400, "Command cannot be empty")
    if len(command) > MAX_COMMAND_LENGTH:
        raise HTTPException(413, "Command is too long")
    if any(ord(ch) < 32 for ch in command):
        raise HTTPException(403, "Control characters are not permitted")

    # Do not support shell composition, redirection, expansion or substitutions.
    # A command must be one executable invocation, not a shell script.
    if any(char in command for char in (";", "|", "&", "`", "$", "<", ">", "\n", "\r")):
        raise HTTPException(403, "Shell operators and command chaining are not permitted")

    try:
        argv = shlex.split(command, posix=True)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid command syntax: {exc}")

    if not argv:
        raise HTTPException(400, "Command cannot be empty")

    executable = argv[0]
    executable_name = os.path.basename(executable)
    for pattern in DENY:
        if pattern.search(executable_name):
            raise HTTPException(403, "Executable rejected by terminal security policy")

    for arg in argv[1:]:
        if arg in (".", "..") or arg.startswith("../") or "/../" in arg:
            raise HTTPException(403, "Parent-directory traversal is not permitted")
        for pattern in DENY_ARGS:
            if pattern.fullmatch(arg):
                raise HTTPException(403, "Argument rejected by terminal security policy")

    # Explicitly block common shell escape / interpreter execution forms.
    if executable_name.lower() in {"docker", "podman"}:
        joined = " ".join(argv[1:]).lower()
        if any(token in joined for token in ("--privileged", "--cap-add", "--device", "--pid=host", "--network=host")):
            raise HTTPException(403, "Privileged container options are not permitted")
        subcommand = argv[1].lower() if len(argv) > 1 else ""
        if subcommand in {"rm", "rmi", "exec", "kill", "prune"}:
            raise HTTPException(403, "This Docker/Podman subcommand is blocked by terminal security policy")
        if subcommand == "system" and len(argv) > 2 and argv[2].lower() == "prune":
            raise HTTPException(403, "Container system prune is blocked")

    return argv


def _build_exec_path() -> str:
    parts = []
    venv_bin = BASE_DIR / "virtual" / "bin"
    if venv_bin.is_dir():
        parts.append(str(venv_bin))
    current_path = os.environ.get("PATH", "")
    if current_path:
        parts.append(current_path)
    default_path = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    if default_path not in parts:
        parts.append(default_path)
    return ":".join(parts)


def execute(argv: list[str], timeout: int):
    try:
        result = subprocess.run(
            argv,
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            close_fds=True,
            env={
                "PATH": _build_exec_path(),
                "LANG": "C.UTF-8",
                "HOME": os.environ.get("HOME", "/tmp"),
            },
        )
        return {
            "returncode": result.returncode,
            "stdout": result.stdout[-20000:],
            "stderr": result.stderr[-20000:],
        }
    except subprocess.TimeoutExpired:
        raise HTTPException(408, f"Command exceeded its {timeout}-second timeout")
    except FileNotFoundError:
        raise HTTPException(404, "Executable was not found on the terminal server PATH")
    except OSError as exc:
        raise HTTPException(500, f"Execution failed: {exc}")


@app.get("/health")
def health():
    return {"ok": True, "service": "restricted-terminal-api"}


@app.post("/v1/execute")
def run_command(request: ExecuteRequest, authorization: Optional[str] = Header(default=None)):
    authorize(authorization)
    argv = validate_command(request.command)
    timeout = request.timeout or DEFAULT_TIMEOUT
    return execute(argv, timeout)
