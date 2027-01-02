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
import signal
import subprocess
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"
REQUIREMENTS_FILE = BASE_DIR / "requirements.txt"
EXPLICIT_REQUIREMENTS_FILE = BASE_DIR / "explicit_requirements.txt"
_IGNORED_PACKAGES = {"pip", "setuptools", "wheel"}


def _normalize_pkg_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _load_base_requirement_names(path: Path = REQUIREMENTS_FILE) -> set[str]:
    names: set[str] = set()
    if not path.is_file():
        return names
    try:
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.split("#", 1)[0].strip()
            if not line or line.startswith("-"):
                continue
            pkg = re.split(r"[<>=!~;\[\s]", line, maxsplit=1)[0].strip()
            if pkg:
                names.add(_normalize_pkg_name(pkg))
    except OSError:
        pass
    return names


def sync_explicit_requirements(output_path: Path = EXPLICIT_REQUIREMENTS_FILE) -> None:
    """Sync explicit_requirements.txt from `pip list --format=freeze` on startup."""
    venv_python = BASE_DIR / "virtual" / "bin" / "python"
    python_exe = str(venv_python) if venv_python.is_file() else sys.executable
    try:
        result = subprocess.run(
            [python_exe, "-m", "pip", "list", "--format=freeze"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if result.returncode != 0:
            return
    except (OSError, subprocess.SubprocessError):
        return

    base_names = _load_base_requirement_names() | _IGNORED_PACKAGES
    extras: list[str] = []
    for raw_line in result.stdout.splitlines():
        line = raw_line.strip()
        if not line or "==" not in line:
            continue
        name = line.split("==", 1)[0].strip()
        if _normalize_pkg_name(name) in base_names:
            continue
        extras.append(line)

    extras.sort(key=lambda item: item.lower())
    header = [
        "# Auto-synced on terminal_server.py startup via `pip list --format=freeze`.",
        "# Preserves extra packages outside requirements.txt when rebuilding virtual/.",
        "",
    ]
    try:
        output_path.write_text("\n".join(header + extras) + "\n", encoding="utf-8")
    except OSError:
        pass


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
AUTO_SHUTOFF_SECONDS = int(ENV_VALUES.get("AUTO_SHUTOFF_SECONDS", "300"))
MAX_COMMAND_LENGTH = 4096

_PROCESS_LOCK = threading.Lock()
_ACTIVE_PROCESSES: dict[int, tuple[subprocess.Popen, threading.Timer]] = {}

@asynccontextmanager
async def lifespan(_app: FastAPI):
    sync_explicit_requirements()
    yield


app = FastAPI(title="Restricted Terminal API", docs_url=None, redoc_url=None, lifespan=lifespan)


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


class StopRequest(BaseModel):
    pid: int = Field(gt=0)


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
    if "&&" in command:
        raise HTTPException(
            403,
            "Command chaining with '&&' is disabled. Use Force UI on a Terminal card, or run a single command / launcher script.",
        )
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


def _terminate_process_group(pid: int, proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    except OSError:
        proc.terminate()
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except OSError:
            proc.kill()


def _auto_shutoff(pid: int) -> None:
    with _PROCESS_LOCK:
        entry = _ACTIVE_PROCESSES.pop(pid, None)
    if entry:
        proc, _timer = entry
        _terminate_process_group(pid, proc)


def _stop_tracked_process(pid: int) -> bool:
    with _PROCESS_LOCK:
        entry = _ACTIVE_PROCESSES.pop(pid, None)
    if not entry:
        return False
    proc, timer = entry
    timer.cancel()
    _terminate_process_group(pid, proc)
    return True


def execute(argv: list[str], timeout: int):
    try:
        proc = subprocess.Popen(
            argv,
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
            env={
                "PATH": _build_exec_path(),
                "LANG": "C.UTF-8",
                "HOME": os.environ.get("HOME", "/tmp"),
            },
        )
        shutoff_timer = threading.Timer(AUTO_SHUTOFF_SECONDS, _auto_shutoff, args=(proc.pid,))
        shutoff_timer.daemon = True
        with _PROCESS_LOCK:
            _ACTIVE_PROCESSES[proc.pid] = (proc, shutoff_timer)
        shutoff_timer.start()
        return {
            "returncode": 0,
            "pid": proc.pid,
            "started": True,
            "auto_shutoff_seconds": AUTO_SHUTOFF_SECONDS,
        }
    except FileNotFoundError:
        raise HTTPException(404, "Executable was not found on the terminal server PATH")
    except OSError as exc:
        raise HTTPException(500, f"Execution failed: {exc}")


def split_chain_commands(command: str) -> list[str]:
    """Split a command string on unquoted && operators without invoking a shell."""
    if not command or not command.strip():
        raise HTTPException(400, "Command cannot be empty")
    if len(command) > MAX_COMMAND_LENGTH:
        raise HTTPException(413, "Command is too long")
    if any(ord(ch) < 32 for ch in command):
        raise HTTPException(403, "Control characters are not permitted")

    parts: list[str] = []
    current: list[str] = []
    quote: Optional[str] = None
    escaped = False
    i = 0
    n = len(command)

    while i < n:
        ch = command[i]
        if escaped:
            current.append(ch)
            escaped = False
            i += 1
            continue
        if ch == "\\" and quote != "'":
            current.append(ch)
            escaped = True
            i += 1
            continue
        if quote is not None:
            if ch == quote:
                quote = None
            current.append(ch)
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            current.append(ch)
            i += 1
            continue
        if ch == "&" and i + 1 < n and command[i + 1] == "&":
            # Reject triple-or-more ampersands (e.g. &&&).
            if i + 2 < n and command[i + 2] == "&":
                raise HTTPException(403, "Shell operators and command chaining are not permitted")
            segment = "".join(current).strip()
            if not segment:
                raise HTTPException(400, "Empty command segment in && chain")
            parts.append(segment)
            current = []
            i += 2
            continue
        current.append(ch)
        i += 1

    if escaped or quote is not None:
        raise HTTPException(400, "Invalid command syntax: unterminated quote or escape")

    tail = "".join(current).strip()
    if not tail:
        raise HTTPException(400, "Empty command segment in && chain")
    parts.append(tail)
    return parts


def validate_command_chain(command: str) -> list[list[str]]:
    segments = split_chain_commands(command)
    # Validate every segment independently before executing any of them.
    return [validate_command(segment) for segment in segments]


def execute_chain(argv_list: list[list[str]], timeout: int):
    deadline = time.monotonic() + timeout
    stdout_parts: list[str] = []
    stderr_parts: list[str] = []
    last_returncode = 0

    for idx, argv in enumerate(argv_list, start=1):
        remaining = int(deadline - time.monotonic())
        if remaining <= 0:
            raise HTTPException(408, f"Command exceeded its {timeout}-second timeout")
        result = execute(argv, remaining)
        if result["stdout"]:
            prefix = f"[step {idx}]\n" if len(argv_list) > 1 else ""
            stdout_parts.append(f"{prefix}{result['stdout']}")
        if result["stderr"]:
            prefix = f"[step {idx}]\n" if len(argv_list) > 1 else ""
            stderr_parts.append(f"{prefix}{result['stderr']}")
        last_returncode = result["returncode"]
        if last_returncode != 0:
            break

    return {
        "returncode": last_returncode,
        "stdout": "\n".join(stdout_parts)[-20000:],
        "stderr": "\n".join(stderr_parts)[-20000:],
    }


@app.get("/health")
def health():
    return {"ok": True, "service": "restricted-terminal-api"}


@app.post("/v1/execute")
def run_command(request: ExecuteRequest, authorization: Optional[str] = Header(default=None)):
    authorize(authorization)
    argv = validate_command(request.command)
    timeout = request.timeout or DEFAULT_TIMEOUT
    return execute(argv, timeout)


@app.post("/v1/stop")
def stop_command(request: StopRequest, authorization: Optional[str] = Header(default=None)):
    authorize(authorization)
    stopped = _stop_tracked_process(request.pid)
    if not stopped:
        raise HTTPException(404, f"No active tracked process found for PID {request.pid}")
    return {"stopped": True, "pid": request.pid}
