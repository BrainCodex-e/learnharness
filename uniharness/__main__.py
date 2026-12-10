"""Entry point.

    uniharness              start the web app (http://localhost:8765)
    uniharness cli          chat in the terminal instead
    uniharness agents       show which agents are installed / signed in
    (uniharness lemida-callback <moodlemobile://…> is run by your desktop after Lemida's sign-in)

The tutor can run on any agent: Claude Code (default), Codex, Gemini CLI, a custom MCP-capable
agent, an OpenAI-compatible endpoint (incl. local models), or an Anthropic API key.
Pick with the 🤖 button in the app, data/settings.yaml, or UNIHARNESS_AGENT=<name>.
"""

from __future__ import annotations

import argparse
import sys
import webbrowser


def main(argv: list[str] | None = None) -> None:
    from . import backends as B
    from .config import Config

    ap = argparse.ArgumentParser(prog="uniharness", description="Personal teaching agent for your courses.")
    ap.add_argument("mode", nargs="?", default="web", choices=["web", "cli", "agents", "lemida-callback"])
    ap.add_argument("link", nargs="?", help=argparse.SUPPRESS)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--agent", choices=list(B.AGENTS), help="override the agent for this run")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--fake", action="store_true", help=argparse.SUPPRESS)  # offline UI testing
    args = ap.parse_args(argv)

    cfg = Config()
    cfg.ensure_dirs()
    if args.mode == "lemida-callback":
        sys.exit(lemida_callback(cfg, args.link or ""))
    settings = B.load_settings(cfg)
    if args.agent:
        settings["agent"] = args.agent

    if args.mode == "agents":
        for k in B.AGENTS:
            st = B.agent_status(cfg, k, settings)
            mark = "✓" if st["ready"] else "·"
            cur = "  ← current" if k == settings["agent"] else ""
            print(f" {mark} {st['label']:<28} {st['plan']:<26} {st['detail']}{cur}")
        return

    def make_llm():
        if args.fake:
            from .llm import FakeLLM

            return FakeLLM([], model="fake")
        b = B.make_backend(cfg, settings)
        b.agent_label = B.AGENTS[settings["agent"]]["label"]
        return b

    def make_brain():
        return None if args.fake else B.make_brain_backend(cfg, settings)

    if args.mode == "cli":
        from .cli import run_cli

        try:
            run_cli(cfg, make_llm(), make_brain())
        except RuntimeError as e:
            print(e, file=sys.stderr)
            sys.exit(1)
        return

    import uvicorn

    from .server import create_app

    app = create_app(cfg, make_llm, make_brain, managed=not args.fake)
    from .store import write_json

    write_json(cfg.data_dir / "server.json", {"host": args.host, "port": args.port})  # for the Lemida sign-in hand-off
    url = f"http://{args.host}:{args.port}"
    st = B.agent_status(cfg, settings["agent"], settings)
    print(f"UniHarness running at {url}  ·  data in {cfg.data_dir}  ·  agent: {st['label']} ({st['plan']})")
    if not st["ready"]:
        print(f"⚠  {st['label']}: {st['detail']}  (switch agents with the 🤖 button)")
    if not args.no_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


def lemida_callback(cfg, link: str) -> int:
    """Your browser opened a moodlemobile:// link after Lemida's sign-in: hand it to the running app."""
    import shutil
    import subprocess

    import httpx

    from .store import read_json

    srv = read_json(cfg.data_dir / "server.json", {"host": "127.0.0.1", "port": 8765})
    host = "127.0.0.1" if srv.get("host") in ("0.0.0.0", "", None) else srv["host"]
    try:
        r = httpx.post(f"http://{host}:{srv.get('port', 8765)}/api/lemida/sso-callback", json={"url": link}, timeout=60)
        ok = r.status_code == 200
        msg = f"Connected as {r.json().get('user', '')} ✓ Back to UniHarness." if ok else r.json().get("detail", r.text)
    except Exception as e:
        ok, msg = False, f"UniHarness isn't running ({e}). Start it and try again."
    print(msg)
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", "UniHarness · Lemida", msg], timeout=10)
    return 0 if ok else 1


if __name__ == "__main__":
    main()
