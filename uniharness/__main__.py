"""Entry point.

    uniharness              start the web app (http://localhost:8765)
    uniharness cli          chat in the terminal instead
    uniharness --port 9000  pick a port

Runs on your Claude subscription through Claude Code by default (no API key).
Set UNIHARNESS_BACKEND=api to use a pay-as-you-go API key instead.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import webbrowser


def make_llm_factory(cfg, fake: bool):
    def make():
        if fake:
            from .llm import FakeLLM

            return FakeLLM([], model="fake")
        if cfg.backend == "api":
            if not os.environ.get("ANTHROPIC_API_KEY"):
                raise RuntimeError("UNIHARNESS_BACKEND=api needs ANTHROPIC_API_KEY.")
            from .llm import AnthropicLLM

            return AnthropicLLM(cfg.model or "claude-opus-5-5", cfg.small_model, cfg.brain_model)
        from .subscription import SubscriptionBackend

        return SubscriptionBackend(cfg.model or None, cfg.brain_model or None, os.environ.get("UNIHARNESS_CLAUDE_CLI"))

    return make


def main(argv: list[str] | None = None) -> None:
    from .config import Config

    ap = argparse.ArgumentParser(prog="uniharness", description="Personal teaching agent for your courses.")
    ap.add_argument("mode", nargs="?", default="web", choices=["web", "cli"])
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--fake", action="store_true", help=argparse.SUPPRESS)  # offline UI testing
    args = ap.parse_args(argv)

    cfg = Config()
    if not args.fake:
        if cfg.backend == "api":
            if not os.environ.get("ANTHROPIC_API_KEY"):
                print("UNIHARNESS_BACKEND=api but ANTHROPIC_API_KEY is not set.", file=sys.stderr)
                sys.exit(1)
        else:
            if os.environ.pop("ANTHROPIC_API_KEY", None):
                # Claude Code prefers an API key over your login; drop it so usage goes to your plan.
                print("ℹ  Ignoring ANTHROPIC_API_KEY so usage counts against your Claude subscription.")
            try:
                import claude_agent_sdk  # noqa: F401
            except ImportError:
                print("The subscription backend needs claude-agent-sdk:  pip install claude-agent-sdk", file=sys.stderr)
                sys.exit(1)
            if not shutil.which("claude") and not os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
                print("ℹ  Tip: sign in once with Claude Code (`claude`, then /login) so UniHarness can use your plan.")

    factory = make_llm_factory(cfg, args.fake)

    if args.mode == "cli":
        from .cli import run_cli

        run_cli(cfg, factory())
        return

    import uvicorn

    from .server import create_app

    app = create_app(cfg, factory)
    url = f"http://{args.host}:{args.port}"
    who = "your Claude subscription (via Claude Code)" if cfg.backend != "api" else "Anthropic API key"
    print(f"UniHarness running at {url}  ·  data in {cfg.data_dir}  ·  using {who}")
    if not args.no_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
