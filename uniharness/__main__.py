"""Entry point.

    uniharness              start the web app (http://localhost:8765)
    uniharness cli          chat in the terminal instead
    uniharness --port 9000  pick a port
"""

from __future__ import annotations

import argparse
import os
import sys
import webbrowser


def make_llm_factory(cfg, fake: bool):
    def make():
        if fake:
            from .llm import FakeLLM

            return FakeLLM([], model="fake")
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise RuntimeError("ANTHROPIC_API_KEY is not set. Put it in your environment (see README).")
        from .llm import AnthropicLLM

        return AnthropicLLM(cfg.model, cfg.small_model, cfg.brain_model)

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
    factory = make_llm_factory(cfg, args.fake)

    if not args.fake and not os.environ.get("ANTHROPIC_API_KEY"):
        print("⚠  ANTHROPIC_API_KEY is not set. Get a key at console.anthropic.com, then:\n"
              "   export ANTHROPIC_API_KEY=sk-ant-...   (Windows: setx ANTHROPIC_API_KEY sk-ant-...)", file=sys.stderr)
        sys.exit(1)

    if args.mode == "cli":
        from .cli import run_cli

        run_cli(cfg, factory())
        return

    import uvicorn

    from .server import create_app

    app = create_app(cfg, factory)
    url = f"http://{args.host}:{args.port}"
    print(f"UniHarness running at {url}  ·  data in {cfg.data_dir}  ·  model {cfg.model}")
    if not args.no_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
