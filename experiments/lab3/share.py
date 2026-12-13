"""Manage a free temporary, bearer-protected Cloudflare tunnel to the Mac API.

start requires prior authorization to expose the endpoint through Cloudflare.
All credentials/config/logs remain in ignored .runtime/, no login-item changes.
"""

import argparse
import json
import os
import re
import secrets
import signal
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / ".runtime"
STATE = RUNTIME / "sharing.json"
TOKEN = RUNTIME / "worker-token"
CONFIG = RUNTIME / "sharing-config.json"


def write(path, data):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    temporary.chmod(0o600)
    temporary.replace(path)


def read(path):
    return json.loads(path.read_text()) if path.exists() else {}


def alive(pid):
    if not pid:
        return False
    p = subprocess.run(
        ["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True
    )
    return (
        p.returncode == 0
        and str(Path(__file__).resolve()) in p.stdout
        and " run" in p.stdout
    )


def status():
    state = read(STATE)
    running = alive(state.get("pid"))
    print(
        json.dumps(
            {
                "running": running,
                "url": state.get("url") if running else None,
                "local_port": state.get("port"),
                "state_file": str(STATE),
                "token_file": str(TOKEN),
            },
            ensure_ascii=False,
        )
    )


def log(path):
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a")


def supervise():
    config = read(CONFIG)
    state = {
        "pid": os.getpid(),
        "port": config["port"],
        "url": None,
        "started_at_unix": time.time(),
    }
    write(STATE, state)
    env = {
        **os.environ,
        "AI_MODE": "local",
        "AI_WORKER_TOKEN": TOKEN.read_text().strip(),
        "AI_MODEL_DIR": config["model_dir"],
        "AI_MODEL_PYTHON": config["python"],
        "AI_RUNTIME_DIR": str(RUNTIME),
        "TRACE_CAPTURE_CONTENT": "0",
        "AI_ATTEMPT_TIMEOUT_SECONDS": "90",
    }
    children = []
    stopped = False

    def stop(_signal, _frame):
        nonlocal stopped
        stopped = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    tunnel_log = RUNTIME / f"tunnel-{os.getpid()}.log"
    api_log = RUNTIME / f"api-{os.getpid()}.log"
    try:
        with log(api_log) as f:
            api = subprocess.Popen(
                [
                    config["python"],
                    "-m",
                    "uvicorn",
                    "backend.model_app:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(config["port"]),
                    "--workers",
                    "1",
                ],
                cwd=ROOT,
                env=env,
                stdout=f,
                stderr=f,
            )
        children.append(api)
        if config.get("render_url"):
            with log(tunnel_log) as f:
                tunnel = subprocess.Popen(
                    [
                        config["python"],
                        "-m",
                        "ml.relay_agent",
                        "--render-url",
                        config["render_url"],
                        "--local-url",
                        f"http://127.0.0.1:{config['port']}",
                        "--token-file",
                        str(RUNTIME / "render-agent-token"),
                        "--local-token-file",
                        str(TOKEN),
                    ],
                    cwd=ROOT,
                    stdout=f,
                    stderr=f,
                )
            state["url"] = config["render_url"]
            state["transport"] = "render-https"
        else:
            with log(tunnel_log) as f:
                tunnel = subprocess.Popen(
                    [
                        config["cloudflared"],
                        "tunnel",
                        "--url",
                        f"http://127.0.0.1:{config['port']}",
                        "--protocol",
                        "http2",
                        "--no-autoupdate",
                    ],
                    cwd=ROOT,
                    stdout=f,
                    stderr=f,
                )
        children.append(tunnel)
        state.update(
            api_pid=api.pid,
            tunnel_pid=tunnel.pid,
            tunnel_log=str(tunnel_log),
            api_log=str(api_log),
        )
        write(STATE, state)
        while not stopped and all(p.poll() is None for p in children):
            if not state["url"]:
                for match in re.finditer(
                    r"https://([a-z0-9-]+)\.trycloudflare\.com",
                    tunnel_log.read_text(errors="replace"),
                ):
                    if match.group(1) != "api":
                        state["url"] = match.group(0)
                        write(STATE, state)
                        break
            time.sleep(0.5)
    finally:
        for p in reversed(children):
            if p.poll() is None:
                p.terminate()
        for p in reversed(children):
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(timeout=5)
        state["stopped_at_unix"] = time.time()
        write(STATE, state)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["start", "run", "status", "stop"])
    parser.add_argument("--python", type=Path)
    parser.add_argument("--model-dir", type=Path)
    parser.add_argument("--cloudflared", type=Path, default=RUNTIME / "bin/cloudflared")
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument(
        "--render-url", help="Use outbound HTTPS polling instead of Cloudflare Tunnel"
    )
    args = parser.parse_args()
    RUNTIME.mkdir(exist_ok=True, mode=0o700)
    if args.action == "run":
        supervise()
        return
    if args.action == "status":
        status()
        return
    if args.action == "stop":
        state = read(STATE)
        if alive(state.get("pid")):
            os.kill(state["pid"], signal.SIGTERM)
            for _ in range(80):
                if not alive(state["pid"]):
                    break
                time.sleep(0.25)
        status()
        return
    if alive(read(STATE).get("pid")):
        status()
        return
    if not args.python or not args.model_dir:
        parser.error("start requires --python and --model-dir")
    paths = [args.python, args.model_dir / "model.safetensors"]
    paths.append(
        RUNTIME / "render-agent-token" if args.render_url else args.cloudflared
    )
    for path in paths:
        if not path.is_file():
            parser.error("Missing local runtime file: " + str(path))
    import socket

    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", args.port))
        except OSError:
            parser.error("Port is occupied; choose --port explicitly")
    if not TOKEN.exists():
        TOKEN.write_text(secrets.token_urlsafe(32))
        TOKEN.chmod(0o600)
    write(
        CONFIG,
        {
            "python": str(args.python.absolute()),
            "model_dir": str(args.model_dir.resolve()),
            "cloudflared": str(args.cloudflared.resolve()),
            "port": args.port,
            "render_url": args.render_url,
        },
    )
    with log(RUNTIME / "sharing-supervisor.log") as f:
        child = subprocess.Popen(
            [str(args.python), str(Path(__file__).resolve()), "run"],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=f,
            stderr=f,
            start_new_session=True,
        )
    for _ in range(90):
        if child.poll() is not None:
            raise RuntimeError(
                "Supervisor stopped; inspect .runtime/sharing-supervisor.log"
            )
        snapshot = read(STATE)
        if snapshot.get("pid") == child.pid and snapshot.get("url"):
            status()
            return
        time.sleep(0.5)
    status()
    raise RuntimeError("URL is not ready yet; inspect local logs")


if __name__ == "__main__":
    main()
