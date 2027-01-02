import base64
import json
import os
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

import requests
import streamlit as st
import streamlit.components.v1 as components

BASE_DIR = Path(__file__).resolve().parent
DATA_FILE = BASE_DIR / "apps.json"
TITLE_IMAGE = BASE_DIR / "server.png"
ENV_FILE = BASE_DIR / ".env"


def load_env_values(path=ENV_FILE):
    values = {}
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

st.set_page_config(
    page_title="Homelab Dashboard",
    page_icon=str(TITLE_IMAGE) if TITLE_IMAGE.exists() else "🖥️",
    layout="wide",
)

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
:root {
  --page:#fffaf2; --panel:#ffefd9; --panel-strong:#ffe6c6;
  --ink:#542b1d; --muted:#98634b; --accent:#e65b32;
  --accent-dark:#c94725; --line:#f1d7bb;
}
html,body,[data-testid="stAppViewContainer"],.stApp {
  background:var(--page)!important; color:var(--ink)!important;
  font-family:Inter,ui-sans-serif,system-ui,sans-serif!important;
}
[data-testid="stHeader"] {
  background:transparent!important;
  height:2.25rem!important;
}
[data-testid="stSidebar"],[data-testid="collapsedControl"] { display:none!important; }
.block-container { max-width:1180px; padding:3.5rem 2rem 4rem!important; }
h1,h2,h3,p,label,[data-testid="stMarkdownContainer"] { color:var(--ink); }
.section-title { font-size:24px; font-weight:800; letter-spacing:-.035em; margin:0; line-height:1.2; }
.section-caption { color:var(--muted)!important; font-size:13px; margin-top:6px; }

/* Card container + hover effect */
[class*="st-key-card-"],
div[data-testid="stVerticalBlockBorderWrapper"] {
  background:#fffdf9!important;
  border:1px solid var(--line)!important;
  border-radius:18px!important;
  padding:16px!important;
  box-shadow:0 8px 22px rgba(110,58,28,.045)!important;
  transition:transform .2s ease, border-color .2s ease, box-shadow .2s ease!important;
}
[class*="st-key-card-"]:hover,
div[data-testid="stVerticalBlockBorderWrapper"]:hover {
  transform:translateY(-3px)!important;
  border-color:var(--accent)!important;
  box-shadow:0 12px 28px rgba(230,91,50,.14), 0 0 0 1px rgba(230,91,50,.22)!important;
}

.app-icon {
  width:42px;height:42px;display:flex;align-items:center;justify-content:center;
  border-radius:13px;background:var(--panel);color:var(--accent);
  font-size:18px;font-weight:850;
  transition:background .2s ease, transform .2s ease;
}
[class*="st-key-card-"]:hover .app-icon {
  background:var(--panel-strong);
  transform:scale(1.05);
}
.app-name { font-size:17px;font-weight:800;margin:13px 0 4px;color:var(--ink); }
.app-detail { color:var(--muted);font-size:12px;overflow-wrap:anywhere;min-height:18px;margin-bottom:10px; }

/* Buttons */
div.stButton>button,div.stLinkButton>a {
  border-radius:11px!important;
  font-weight:750!important;
  min-height:42px!important;
  box-shadow:none!important;
  transition:background .18s ease, border-color .18s ease, color .18s ease, transform .15s ease, box-shadow .18s ease!important;
}
div.stButton>button[kind="primary"],
div.stButton>button[data-testid="stBaseButton-primary"],
.st-key-add_app_button button {
  background:var(--accent)!important;
  border:1px solid var(--accent)!important;
  color:#ffffff!important;
}
div.stButton>button[kind="primary"] *,
div.stButton>button[data-testid="stBaseButton-primary"] *,
.st-key-add_app_button button * {
  color:#ffffff!important;
}
div.stButton>button[kind="primary"]:hover,
div.stButton>button[data-testid="stBaseButton-primary"]:hover,
.st-key-add_app_button button:hover {
  background:var(--accent-dark)!important;
  border-color:var(--accent-dark)!important;
  color:#ffffff!important;
  transform:translateY(-1px)!important;
  box-shadow:0 6px 16px rgba(230,91,50,.28)!important;
}
div.stButton>button[kind="secondary"],
div.stButton>button[data-testid="stBaseButton-secondary"] {
  background:var(--panel)!important;
  border:1px solid var(--panel)!important;
  color:var(--accent)!important;
}
div.stButton>button[kind="secondary"] *,
div.stButton>button[data-testid="stBaseButton-secondary"] * {
  color:var(--accent)!important;
}
div.stLinkButton>a {
  display:flex;width:100%;justify-content:center;align-items:center;
  background:var(--panel)!important;
  color:var(--accent)!important;
  border:1px solid var(--panel)!important;
  text-decoration:none!important;
}
div.stLinkButton>a * { color:var(--accent)!important; }
div.stButton>button[kind="secondary"]:hover,
div.stButton>button[data-testid="stBaseButton-secondary"]:hover,
div.stLinkButton>a:hover {
  background:var(--panel-strong)!important;
  border-color:#efc49f!important;
  color:var(--accent-dark)!important;
  transform:translateY(-1px)!important;
}
div.stButton>button[kind="secondary"]:hover *,
div.stButton>button[data-testid="stBaseButton-secondary"]:hover *,
div.stLinkButton>a:hover * {
  color:var(--accent-dark)!important;
}

/* Edit & Trash icon buttons */
[class*="st-key-edit-"] button,
[class*="st-key-remove-"] button {
  min-height:34px!important;
  height:34px!important;
  width:34px!important;
  padding:0!important;
  border:0!important;
  border-radius:9px!important;
  background:transparent!important;
  color:#a77d68!important;
}
[class*="st-key-edit-"] button *,
[class*="st-key-remove-"] button * { color:#a77d68!important; }
[class*="st-key-edit-"] button:hover,
[class*="st-key-remove-"] button:hover {
  background:#fde9e2!important;
  color:var(--accent-dark)!important;
  transform:none!important;
  box-shadow:none!important;
}
[class*="st-key-edit-"] button:hover *,
[class*="st-key-remove-"] button:hover * { color:var(--accent-dark)!important; }

div[data-testid="stTextInput"] input,div[data-testid="stTextArea"] textarea {
  background:#fffdf9!important;color:var(--ink)!important;
  border:1px solid var(--line)!important;border-radius:11px!important;
}
div[data-testid="stTextInput"] label,div[data-testid="stTextArea"] label,
div[data-testid="stRadio"] label { color:var(--muted)!important; }
div[data-testid="stDialog"]>div {
  background:#fffdf9!important;border:1px solid var(--line)!important;border-radius:20px!important;
}
.empty-state {
  background:#fff4e5;border:1px dashed #e7bd9e;border-radius:18px;
  padding:42px 20px;text-align:center;color:var(--muted);
}
@media(max-width:650px) { .block-container{padding:2.5rem 1rem 3rem!important;} }
</style>
""", unsafe_allow_html=True)


def load_apps():
    try:
        value = json.loads(DATA_FILE.read_text(encoding="utf-8")) if DATA_FILE.exists() else []
        return value if isinstance(value, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def save_apps(items):
    DATA_FILE.write_text(json.dumps(items, indent=2), encoding="utf-8")


def normalize_url(value):
    value = value.strip()
    if not value:
        return ""
    if any(ch.isspace() for ch in value):
        raise ValueError("Enter a valid HTTP or HTTPS URL without spaces. Use Terminal mode for commands.")
    if "://" not in value:
        value = "http://" + value
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Enter a valid HTTP or HTTPS URL.")
    return value


def check_url_health(target_url, min_wait=5, max_wait=10):
    time.sleep(min_wait)
    deadline = time.monotonic() + max(0, max_wait - min_wait)
    while True:
        try:
            response = requests.get(target_url, timeout=1.5)
            if response.status_code < 500:
                return True
        except requests.RequestException:
            pass
        if time.monotonic() >= deadline:
            return False
        time.sleep(1)


def open_url_in_browser(target_url):
    components.html(
        f"<script>window.open({json.dumps(target_url)}, '_blank', 'noopener');</script>",
        height=0,
    )


def run_terminal_command(command, force_ui=False, target_url="", app_id=None):
    env_values = load_env_values()
    api_url = env_values.get("TERMINAL_API_URL", "http://127.0.0.1:8765").rstrip("/")
    api_token = env_values.get("TERMINAL_API_TOKEN", "").strip()
    if not api_token:
        st.error("Terminal API token is not configured. Set TERMINAL_API_TOKEN in .env.")
        return False
    try:
        response = requests.post(
            f"{api_url}/v1/execute",
            headers={"Authorization": f"Bearer {api_token}"},
            json={"command": command},
            timeout=10,
        )
        try:
            payload = response.json()
        except ValueError:
            payload = {"detail": response.text}
        if response.ok:
            pid = payload.get("pid")
            shutoff_sec = payload.get("auto_shutoff_seconds", 300)
            if app_id and pid:
                pids = st.session_state.setdefault("running_pids", {})
                pids[app_id] = pid
            shutoff_min = max(1, round(shutoff_sec / 60))
            if force_ui and target_url:
                with st.spinner(f"Waiting for {target_url}…"):
                    healthy = check_url_health(target_url, min_wait=5, max_wait=10)
                if healthy:
                    open_url_in_browser(target_url)
                    st.toast(f"Opening {target_url}… (auto-stop in {shutoff_min}m)")
                else:
                    st.warning(f"Command started, but {target_url} did not respond within 10s.")
                return True
            if pid:
                st.toast(f"Started (PID {pid}, auto-stop in {shutoff_min}m).")
            else:
                st.toast("Command started.")
            return False
        else:
            st.error(payload.get("detail", "Terminal API rejected the command."))
            return False
    except requests.Timeout:
        st.error("The terminal request timed out.")
        return False
    except requests.RequestException as exc:
        st.error(f"Cannot reach terminal server: {exc}")
        return False


def stop_terminal_process(pid, app_id=None):
    env_values = load_env_values()
    api_url = env_values.get("TERMINAL_API_URL", "http://127.0.0.1:8765").rstrip("/")
    api_token = env_values.get("TERMINAL_API_TOKEN", "").strip()
    if not api_token:
        st.error("Terminal API token is not configured. Set TERMINAL_API_TOKEN in .env.")
        return
    try:
        response = requests.post(
            f"{api_url}/v1/stop",
            headers={"Authorization": f"Bearer {api_token}"},
            json={"pid": int(pid)},
            timeout=10,
        )
        if response.ok:
            st.toast(f"Stopped PID {pid}.")
        else:
            try:
                detail = response.json().get("detail", "Could not stop process.")
            except ValueError:
                detail = response.text
            st.warning(detail)
    except requests.RequestException as exc:
        st.error(f"Cannot reach terminal server: {exc}")
    finally:
        if app_id:
            st.session_state.get("running_pids", {}).pop(app_id, None)


def get_used_ports(items):
    entries = []
    for item in items:
        raw_url = (item.get("url") or "").strip()
        if not raw_url:
            continue
        try:
            parsed = urlparse(raw_url)
            port = parsed.port
        except ValueError:
            port = None
        if port is not None:
            entries.append((port, item.get("name", "Unnamed app"), raw_url, item.get("mode", "url").upper()))
    entries.sort(key=lambda entry: (entry[0], entry[1].casefold()))
    return entries


apps = load_apps()
used_ports = get_used_ports(apps)

# The image is used as the browser tab icon. The dashboard keeps the compact
# original application-card layout, without a separate hero/banner panel.
head_left, head_ports, head_right = st.columns([1, 0.24, 0.22], gap="small", vertical_alignment="center")
with head_left:
    st.markdown('<div class="section-title">Your applications</div>', unsafe_allow_html=True)
    st.markdown(
        f'<div class="section-caption">{len(apps)} apps saved · Choose Terminal to execute a command or URL to open a web app.</div>',
        unsafe_allow_html=True,
    )
with head_ports:
    with st.popover(f"Ports ({len(used_ports)})", use_container_width=True):
        if used_ports:
            for port, app_name, raw_url, app_mode in used_ports:
                st.markdown(f"**`:{port}`** · {app_name} `{app_mode}`  \n{raw_url}")
        else:
            st.caption("No ports tracked yet. Add a URL or enable Force UI on a Terminal card.")
with head_right:
    add_clicked = st.button("＋ Add app", key="add_app_button", type="primary", use_container_width=True)


@st.dialog("Add an app")
def add_app_dialog():
    name = st.text_input("App name", placeholder="e.g. Portainer or MarkItDown", key="add_app_name")
    mode = st.radio(
        "Launch method",
        ["URL", "Terminal", "Both"],
        horizontal=True,
        key="add_app_mode",
    )
    url = ""
    command = ""
    stop_command = ""
    force_ui = False
    if mode in ("URL", "Both"):
        url = st.text_input("App URL", placeholder="http://192.168.1.10:9000", key="add_app_url")
    if mode in ("Terminal", "Both"):
        command = st.text_area(
            "Command",
            placeholder="docker start my-container",
            height=100,
            help="Enter a single command. Chaining with '&&' is disabled; use Force UI on a Terminal card or a launcher script instead.",
            key="add_app_command",
        )
    if mode == "Terminal":
        stop_command = st.text_input(
            "Stop command (optional)",
            placeholder="docker stop my-container",
            help="Optional command shown as a STOP button on the card.",
            key="add_app_stop_command",
        )
        force_ui = st.toggle(
            "Force UI",
            value=False,
            key="add_app_force_ui",
            help="When ON, waits 5–10s after starting the command, checks the Target URL health once, and opens it in a new browser tab.",
        )
        if force_ui:
            url = st.text_input("Target URL", placeholder="http://127.0.0.1:5020/", key="add_app_url")
    if st.button("Save app", key="save_app_button", type="primary", use_container_width=True):
        try:
            name = name.strip()
            needs_url = mode in ("URL", "Both") or (mode == "Terminal" and force_ui)
            normalized_url = normalize_url(url) if needs_url else ""
            if not name:
                raise ValueError("App name is required.")
            if needs_url and not normalized_url:
                raise ValueError("Enter a valid Target URL." if mode == "Terminal" else "Enter a valid App URL.")
            if mode in ("Terminal", "Both") and not command.strip():
                raise ValueError("Enter a command.")
            current = load_apps()
            if any(x.get("name", "").casefold() == name.casefold() for x in current):
                raise ValueError("An app with that name already exists.")
            current.append({
                "id": uuid.uuid4().hex[:12],
                "name": name,
                "mode": mode.lower(),
                "url": normalized_url,
                "command": command.strip(),
                "stop_command": stop_command.strip() if mode == "Terminal" else "",
                "force_ui": bool(force_ui) if mode == "Terminal" else False,
            })
            save_apps(current)
            for k in (
                "add_app_name",
                "add_app_mode",
                "add_app_url",
                "add_app_command",
                "add_app_stop_command",
                "add_app_force_ui",
            ):
                st.session_state.pop(k, None)
            st.rerun()
        except ValueError as exc:
            st.error(str(exc))


@st.dialog("Edit app")
def edit_app_dialog(item):
    app_id = item.get("id", "")
    current_mode = item.get("mode", "url").lower()
    mode_options = ["URL", "Terminal", "Both"]
    default_index = {"url": 0, "terminal": 1, "both": 2}.get(current_mode, 0)

    name = st.text_input(
        "App name",
        value=item.get("name", ""),
        placeholder="e.g. Portainer or MarkItDown",
        key=f"edit_name_{app_id}",
    )
    mode = st.radio(
        "Launch method",
        mode_options,
        index=default_index,
        horizontal=True,
        key=f"edit_mode_{app_id}",
    )
    url = ""
    command = ""
    stop_command = ""
    force_ui = False
    if mode in ("URL", "Both"):
        url = st.text_input(
            "App URL",
            value=item.get("url", ""),
            placeholder="http://192.168.1.10:9000",
            key=f"edit_url_{app_id}",
        )
    if mode in ("Terminal", "Both"):
        command = st.text_area(
            "Command",
            value=item.get("command", ""),
            placeholder="docker start my-container",
            height=100,
            help="Enter a single command. Chaining with '&&' is disabled; use Force UI on a Terminal card or a launcher script instead.",
            key=f"edit_command_{app_id}",
        )
    if mode == "Terminal":
        stop_command = st.text_input(
            "Stop command (optional)",
            value=item.get("stop_command", ""),
            placeholder="docker stop my-container",
            help="Optional command shown as a STOP button on the card.",
            key=f"edit_stop_command_{app_id}",
        )
        force_ui = st.toggle(
            "Force UI",
            value=bool(item.get("force_ui", False)),
            key=f"edit_force_ui_{app_id}",
            help="When ON, waits 5–10s after starting the command, checks the Target URL health once, and opens it in a new browser tab.",
        )
        if force_ui:
            url = st.text_input(
                "Target URL",
                value=item.get("url", ""),
                placeholder="http://127.0.0.1:5020/",
                key=f"edit_url_{app_id}",
            )
    if st.button("Save changes", key=f"save_edit_{app_id}", type="primary", use_container_width=True):
        try:
            name = name.strip()
            needs_url = mode in ("URL", "Both") or (mode == "Terminal" and force_ui)
            normalized_url = normalize_url(url) if needs_url else ""
            if not name:
                raise ValueError("App name is required.")
            if needs_url and not normalized_url:
                raise ValueError("Enter a valid Target URL." if mode == "Terminal" else "Enter a valid App URL.")
            if mode in ("Terminal", "Both") and not command.strip():
                raise ValueError("Enter a command.")
            current = load_apps()
            if any(
                x.get("id") != app_id and x.get("name", "").casefold() == name.casefold()
                for x in current
            ):
                raise ValueError("An app with that name already exists.")
            updated = []
            for x in current:
                if x.get("id") == app_id:
                    updated.append({
                        "id": app_id,
                        "name": name,
                        "mode": mode.lower(),
                        "url": normalized_url,
                        "command": command.strip(),
                        "stop_command": stop_command.strip() if mode == "Terminal" else "",
                        "force_ui": bool(force_ui) if mode == "Terminal" else False,
                    })
                else:
                    updated.append(x)
            save_apps(updated)
            for k in (
                f"edit_name_{app_id}",
                f"edit_mode_{app_id}",
                f"edit_url_{app_id}",
                f"edit_command_{app_id}",
                f"edit_stop_command_{app_id}",
                f"edit_force_ui_{app_id}",
            ):
                st.session_state.pop(k, None)
            st.rerun()
        except ValueError as exc:
            st.error(str(exc))


@st.dialog("Remove application?")
def confirm_remove_dialog(app_id, app_name):
    st.write(f"Remove **{app_name}** from this dashboard?")
    st.caption("This removes only the shortcut. It does not stop or delete the service.")
    keep_col, remove_col = st.columns(2)
    with keep_col:
        if st.button("Cancel", use_container_width=True):
            st.rerun()
    with remove_col:
        if st.button("Yes, remove", type="primary", use_container_width=True):
            save_apps([x for x in load_apps() if x.get("id") != app_id])
            st.rerun()


if add_clicked:
    add_app_dialog()

if not apps:
    st.markdown("""
<div class="empty-state">
  <div style="font-size:30px;color:#e65b32;margin-bottom:8px">＋</div>
  <b style="color:#542b1d">Your launchpad is ready</b><br>
  Add the first app you want quick access to.
</div>
""", unsafe_allow_html=True)
else:
    columns = st.columns(3, gap="large")
    for index, item in enumerate(apps):
        app_id = item.get("id", str(index))
        app_name = item.get("name", "Unnamed app")
        url = item.get("url", "")
        command = item.get("command", "")
        mode = item.get("mode", "both" if url and command else ("terminal" if command else "url")).lower()

        with columns[index % 3]:
            with st.container(border=True, key=f"card-{app_id}"):
                top_icon, top_edit, top_trash = st.columns([4, 1, 1], vertical_alignment="center")
                with top_icon:
                    st.markdown(
                        f'<div class="app-icon">{app_name[:1].upper()}</div>',
                        unsafe_allow_html=True,
                    )
                with top_edit:
                    if st.button(
                        " ",
                        key=f"edit-{app_id}",
                        icon=":material/edit:",
                        help="Edit app",
                        type="secondary",
                    ):
                        edit_app_dialog(item)
                with top_trash:
                    if st.button(
                        " ",
                        key=f"remove-{app_id}",
                        icon=":material/delete_outline:",
                        help="Remove app",
                        type="secondary",
                    ):
                        confirm_remove_dialog(app_id, app_name)

                st.markdown(f'<div class="app-name">{app_name}</div>', unsafe_allow_html=True)
                detail = url if url else command
                if detail:
                    st.markdown(f'<div class="app-detail">{detail}</div>', unsafe_allow_html=True)
                else:
                    st.markdown('<div class="app-detail">No URL or command configured</div>', unsafe_allow_html=True)

                if mode == "url":
                    if url:
                        st.link_button("LAUNCH APP", url, use_container_width=True)
                    else:
                        st.button("MISSING URL", key=f"missing-{app_id}", use_container_width=True, disabled=True)
                elif mode == "terminal":
                    force_ui = bool(item.get("force_ui", False))
                    stop_command = (item.get("stop_command") or "").strip()
                    tracked_pid = st.session_state.get("running_pids", {}).get(app_id)
                    if (stop_command or tracked_pid) and command:
                        run_col, stop_col = st.columns(2, gap="small")
                        with run_col:
                            if st.button(
                                "RUN",
                                key=f"terminal-{app_id}",
                                use_container_width=True,
                                type="secondary",
                            ):
                                show_open_link = run_terminal_command(
                                    command,
                                    force_ui=force_ui,
                                    target_url=url,
                                    app_id=app_id,
                                )
                                if show_open_link and url:
                                    st.link_button("OPEN UI", url, use_container_width=True)
                        with stop_col:
                            stop_label = f"STOP"
                            if st.button(
                                stop_label,
                                key=f"stop-{app_id}",
                                use_container_width=True,
                                type="secondary",
                                help=f"Stop PID {tracked_pid}" if tracked_pid else "Run stop command",
                            ):
                                if stop_command:
                                    run_terminal_command(stop_command)
                                if tracked_pid:
                                    stop_terminal_process(tracked_pid, app_id=app_id)
                    elif command and st.button(
                        "RUN COMMAND",
                        key=f"terminal-{app_id}",
                        use_container_width=True,
                        type="secondary",
                    ):
                        show_open_link = run_terminal_command(
                            command,
                            force_ui=force_ui,
                            target_url=url,
                            app_id=app_id,
                        )
                        if show_open_link and url:
                            st.link_button("OPEN UI", url, use_container_width=True)
                elif mode == "both":
                    terminal_col, url_col = st.columns(2, gap="small")
                    with terminal_col:
                        if command and st.button(
                            "TERMINAL",
                            key=f"terminal-{app_id}",
                            use_container_width=True,
                            type="secondary",
                        ):
                            run_terminal_command(command)
                    with url_col:
                        if url:
                            st.link_button("URL", url, use_container_width=True)
