"""Which agent runs the tutor. Pick in the app (🤖 button) or in data/settings.yaml.

    claude-code        Claude Code on your Claude plan (default)
    codex              OpenAI Codex CLI on your ChatGPT plan
    gemini             Gemini CLI on your Google account
    custom             any command-line agent that speaks MCP (you give the command)
    openai-compatible  Ollama / LM Studio / OpenRouter / OpenAI / Gemini API / any /v1/chat/completions
    anthropic-api      Anthropic API key (pay as you go)

The teaching system (probe, brain, learner model, skills, tools) is identical for all of them.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import yaml

AGENTS = {
    "claude-code": {"label": "Claude Code", "plan": "your Claude plan", "login": "run `claude`, then /login"},
    "codex": {"label": "Codex", "plan": "your ChatGPT plan", "login": "run `codex login`"},
    "gemini": {"label": "Gemini CLI", "plan": "your Google account", "login": "run `gemini` once and sign in"},
    "custom": {"label": "Custom agent", "plan": "the agent's own account", "login": "depends on the agent"},
    "openai-compatible": {"label": "OpenAI-compatible endpoint", "plan": "local model or API key", "login": "set the endpoint below"},
    "anthropic-api": {"label": "Anthropic API key", "plan": "pay as you go", "login": "set ANTHROPIC_API_KEY"},
}

DEFAULT_SETTINGS = {
    "agent": "claude-code",
    "model": "",  # empty = the agent's default
    "brain_agent": "same",  # which agent extracts knowledge into the brain in the background
    "brain_model": "",
    "openai_compatible": {"preset": "ollama", "base_url": "http://localhost:11434/v1", "api_key_env": "", "model": "qwen3:14b"},
    "custom": {"command": "", "label": "Custom agent"},
    # Web research: harness tools for every agent + each agent's own web search where it has one.
    "web": {"enabled": True, "provider": "auto", "native": True},
}

LEGACY = {"subscription": "claude-code", "api": "anthropic-api"}


def settings_path(cfg) -> Path:
    return cfg.data_dir / "settings.yaml"


def load_settings(cfg) -> dict:
    p = settings_path(cfg)
    s = {}
    if p.exists():
        try:
            s = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            s = {}
    merged = {**DEFAULT_SETTINGS, **s}
    for k in ("openai_compatible", "custom", "web"):
        merged[k] = {**DEFAULT_SETTINGS[k], **(s.get(k) or {})}
    # Environment variables win (handy for scripts): UNIHARNESS_AGENT / legacy UNIHARNESS_BACKEND / UNIHARNESS_MODEL
    env_agent = os.environ.get("UNIHARNESS_AGENT") or os.environ.get("UNIHARNESS_BACKEND")
    if env_agent:
        merged["agent"] = LEGACY.get(env_agent, env_agent)
    if os.environ.get("UNIHARNESS_MODEL"):
        merged["model"] = os.environ["UNIHARNESS_MODEL"]
    if os.environ.get("UNIHARNESS_BRAIN_MODEL"):
        merged["brain_model"] = os.environ["UNIHARNESS_BRAIN_MODEL"]
    if merged["agent"] not in AGENTS:
        merged["agent"] = "claude-code"
    return merged


def save_settings(cfg, s: dict) -> None:
    clean = {k: s.get(k, v) for k, v in DEFAULT_SETTINGS.items()}
    settings_path(cfg).parent.mkdir(parents=True, exist_ok=True)
    settings_path(cfg).write_text(
        "# Which agent runs your tutor. Edit here or with the 🤖 button in the app.\n" + yaml.safe_dump(clean, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )


def make_backend(cfg, s: dict | None = None, kind: str | None = None, model: str | None = None):
    s = s or load_settings(cfg)
    kind = kind or s["agent"]
    model = model if model is not None else (s.get("model") or None)
    if kind == "claude-code":
        if os.environ.pop("ANTHROPIC_API_KEY", None):
            print("ℹ  Ignoring ANTHROPIC_API_KEY so Claude Code uses your Claude subscription.")
        from .subscription import SubscriptionBackend

        brain_model = s.get("brain_model") or "sonnet"
        w = s.get("web") or {}
        return SubscriptionBackend(model, brain_model, os.environ.get("UNIHARNESS_CLAUDE_CLI"),
                                   native_web=bool(w.get("enabled", True) and w.get("native", True)))
    if kind in ("codex", "gemini", "custom"):
        from .cli_agents import CLIAgentBackend

        c = s.get("custom") or {}
        w = s.get("web") or {}
        return CLIAgentBackend(kind, model, command=c.get("command") if kind == "custom" else None,
                               native_web=bool(w.get("enabled", True) and w.get("native", True)))
    if kind == "openai-compatible":
        from .openai_compat import OpenAICompatLLM

        o = dict(s["openai_compatible"])
        if model:
            o["model"] = model
        return OpenAICompatLLM.from_settings(o)
    if kind == "anthropic-api":
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise RuntimeError("Set ANTHROPIC_API_KEY to use the Anthropic API.")
        from .llm import AnthropicLLM

        return AnthropicLLM(model or "claude-opus-5-5", cfg.small_model, s.get("brain_model") or "claude-sonnet-5-5")
    raise RuntimeError(f"Unknown agent {kind}")


def make_brain_backend(cfg, s: dict | None = None):
    """Background knowledge extraction can use a different (e.g. cheaper or local) agent."""
    s = s or load_settings(cfg)
    if s.get("brain_agent") in (None, "", "same"):
        return None
    return make_backend(cfg, s, kind=s["brain_agent"], model=s.get("brain_model") or None)


def _run(argv: list[str], timeout: int = 8) -> tuple[int, str]:
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def agent_status(cfg, kind: str, s: dict | None = None) -> dict:
    """Is this agent usable right now? Cheap checks only (no model calls)."""
    s = s or load_settings(cfg)
    info = {"key": kind, **AGENTS[kind], "ready": False, "detail": ""}
    if kind == "claude-code":
        try:
            import claude_agent_sdk  # noqa: F401

            info["ready"] = True
            info["detail"] = "Claude Code is bundled with the app" + (" and installed" if shutil.which("claude") else "") + ". Sign in once with `claude` → /login."
        except ImportError:
            info["detail"] = "pip install claude-agent-sdk"
    elif kind in ("codex", "gemini"):
        exe = shutil.which(kind)
        if not exe:
            pkg = "@openai/codex" if kind == "codex" else "@google/gemini-cli"
            info["detail"] = f"Not installed: npm install -g {pkg}"
        else:
            info["ready"] = True
            if kind == "codex":
                rc, out = _run([exe, "login", "status"])
                info["detail"] = out.splitlines()[-1] if out else "installed"
                info["ready"] = rc == 0
                if rc != 0:
                    info["detail"] = "Installed, not signed in: run `codex login`"
            else:
                info["detail"] = "Installed. Sign in by running `gemini` once."
    elif kind == "custom":
        cmd = (s.get("custom") or {}).get("command", "")
        info["ready"] = bool(cmd)
        info["detail"] = "Command: " + cmd if cmd else "Give a command template, e.g. `myagent --mcp {mcp_url} --prompt-file {prompt_file}`"
    elif kind == "openai-compatible":
        o = s["openai_compatible"]
        key_env = o.get("api_key_env")
        if key_env and not os.environ.get(key_env):
            info["detail"] = f"{key_env} is not set"
        elif not o.get("model"):
            info["detail"] = "Pick a model"
        else:
            info["ready"] = True
            info["detail"] = f"{o.get('base_url')} · {o.get('model')}"
    elif kind == "anthropic-api":
        info["ready"] = bool(os.environ.get("ANTHROPIC_API_KEY"))
        info["detail"] = "ANTHROPIC_API_KEY is set" if info["ready"] else "ANTHROPIC_API_KEY is not set"
    return info
