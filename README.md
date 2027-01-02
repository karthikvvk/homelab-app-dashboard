# Server Dashboard — Streamlit + Generic Restricted Terminal API

## Architecture

- `app.py`: Streamlit dashboard. Saves application cards in `apps.json`.
- `terminal_server.py`: separate FastAPI service. Accepts a complete command string and executes it as an argument vector.
- `apps.json`: dashboard application entries.
- `server.png`: optional browser-tab icon. Put it beside `app.py`.
- No `command_profiles.json` is used.

The dashboard supports URL, Terminal, or Both launch modes. It only renders the launch buttons configured for each card.

## Install

```bash
python3 -m venv virtual
source virtual/bin/activate
pip install -r requirements.txt
pip install -r explicit_requirements.txt
```

On first run (if `explicit_requirements.txt` does not exist yet), copy the example file first:

```bash
cp explicit_requirements.txt.example explicit_requirements.txt
```

When clearing and rebuilding `virtual/` (for example, after renaming or moving the repository folder), run **both** install commands so dashboard dependencies and any extra packages used by your app cards are restored:

```bash
rm -rf virtual
python3 -m venv virtual
source virtual/bin/activate
pip install -r requirements.txt
pip install -r explicit_requirements.txt
```

`terminal_server.py` automatically syncs `explicit_requirements.txt` on startup using `pip list --format=freeze` (excluding packages already in `requirements.txt`). `explicit_requirements.txt` is ignored by git so host-specific packages stay local.

Generate a token:

```bash
python3 -c 'import secrets; print(secrets.token_urlsafe(40))'
```

Set the same token in a `.env` file beside `app.py` (ignored by git):

```bash
cat > ./.env <<'EOF'
TERMINAL_API_TOKEN=paste-a-long-random-token-here
TERMINAL_API_URL=http://127.0.0.1:8765
EOF
chmod 600 ./.env
```

Both `app.py` and `terminal_server.py` read configuration directly from `.env`.

Start the Terminal API:

```bash
uvicorn terminal_server:app --host 127.0.0.1 --port 8765
```

Start Streamlit in another terminal with the same environment variables:

```bash
streamlit run app.py --server.address 127.0.0.1 --server.port 8501
```

## Add an application

Click **Add app** and select:

- **URL**: saves a web address and displays one `LAUNCH APP` button.
- **Terminal**: saves a command and displays one `RUN COMMAND` button.
- **Both**: saves both and displays Terminal and URL buttons.

Commands are stored as text in `apps.json`. There is no per-command registration or profile file. When clicked, the dashboard sends the command string to `POST /v1/execute`.

Examples of command strings you may configure, subject to the server's security checks and the operating-system permissions of the service account:

```text
docker start container_name
docker stop container_name
docker ps
```

The API uses `shlex.split` and `subprocess.run(..., shell=False)`. It does not pass the command through Bash or another shell. Shell operators such as `;`, `&&`, pipes, redirects, command substitution and newlines are rejected.

## Security model — read carefully

This implementation deliberately removes command profiles, so the terminal API is now a generic command executor with a deny-list. This is more convenient but materially less restrictive than the previous profile allowlist.

The server currently:

- Requires a bearer token.
- Rejects common privilege escalation, deletion, permission changes, host-control and shell executable names.
- Rejects shell composition and redirection characters.
- Rejects selected dangerous Docker/Podman privilege flags.
- Uses `shell=False`.
- Enforces a default timeout of 120 seconds, configurable with `TERMINAL_COMMAND_TIMEOUT`.
- Caps per-request timeout using `TERMINAL_MAX_TIMEOUT` (default 300 seconds).
- Captures and returns bounded stdout/stderr output.

**A deny-list is not a complete security boundary.** It cannot reliably make arbitrary command execution safe. Other executables can perform destructive or privileged operations, and command-specific options may provide alternate paths around a deny-list. `shell=False` prevents shell metacharacters from being interpreted by a shell; it does not make the executable or its arguments harmless.

Required deployment precautions:

1. Run the Terminal API as a dedicated, unprivileged OS account. Never run it as root.
2. Bind it to `127.0.0.1` or a private interface. Do not expose it directly to the public internet.
3. Keep the bearer token secret and use a firewall or authenticated reverse proxy if remote access is required.
4. Docker socket access or membership in the `docker` group can effectively grant root-equivalent host control. Treat it as a major privilege grant. Consider rootless Docker or a narrowly scoped Docker socket proxy.
5. Restrict the service account's filesystem access and permissions independently of this API.
6. Review the deny rules for the actual commands and host environment. Do not assume the regex list blocks every dangerous operation.

For a multi-user or internet-facing system, use an explicit executable/argument allowlist or isolated job runner rather than a generic command endpoint.

## Timeout configuration

Defaults:

- Terminal API command timeout: 120 seconds.
- Maximum accepted timeout: 300 seconds.
- Streamlit HTTP wait: 130 seconds.

Set these before starting the terminal service if needed:

```bash
export TERMINAL_COMMAND_TIMEOUT=120
export TERMINAL_MAX_TIMEOUT=300
```

The Streamlit request currently waits 130 seconds. If you increase the API's default command timeout above 120 seconds, also increase the `timeout=130` value in `app.py`.

## systemd service files

systemd requires absolute paths in unit files, so `./terminal-server.service` and `./streamlit-dashboard.service` use `__APP_DIR__` and `__USER__` placeholders.

Run these commands from inside the repository root (`./`) to populate them dynamically with your current `$PWD` and `$USER`, then enable and start both services:

```bash
sed -e "s|__APP_DIR__|$PWD|g" -e "s|__USER__|$USER|g" ./terminal-server.service | sudo tee /etc/systemd/system/terminal-server.service > /dev/null
sed -e "s|__APP_DIR__|$PWD|g" -e "s|__USER__|$USER|g" ./streamlit-dashboard.service | sudo tee /etc/systemd/system/streamlit-dashboard.service > /dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now terminal-server.service streamlit-dashboard.service
```

Check status and logs:

```bash
sudo systemctl status terminal-server.service streamlit-dashboard.service
journalctl -u terminal-server.service -n 50
```

> **Note:** `./terminal-server.service` includes `ProtectSystem=strict` and `NoNewPrivileges=true`. If commands like `distrobox` fail under systemd because they need write access outside `./`, check `journalctl -u terminal-server.service -n 50` and adjust those hardening lines.

## Files and persistence

`apps.json` is stored in the same directory as `app.py`. It is created automatically when an app is first saved. Back it up if you want to preserve dashboard entries.
