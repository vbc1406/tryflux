"""Model catalog and provider registry.

The catalog is plain data (``models.json``). Providers are either
OpenAI-compatible (one adapter covers OpenAI, Google, Groq, Mistral, Ollama,
vLLM, LM Studio, OpenRouter, Together, ...) or Anthropic's Messages API.
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from importlib import resources
from typing import Any

# Claude 4.7 and later (and every 5.x) reject non-default temperature / top_p / top_k.
_CLAUDE_FIXED_SAMPLING = re.compile(
    r"claude-(?:opus|sonnet|haiku|fable|mythos)-(?:4-(?:[7-9]|\d{2})|[5-9])(?:-|$)"
)

TASK_TYPES = (
    "simple_qa",
    "conversation",
    "translation",
    "classification",
    "extraction",
    "summarization",
    "code_generation",
    "code_review",
    "creative_writing",
    "analysis",
    "reasoning",
    "long_document",
    "general",
)


@dataclass
class Provider:
    """An upstream API that serves one or more models."""

    name: str
    base_url: str
    style: str = "openai"  # "openai" (chat/completions) or "anthropic" (messages)
    api_key_env: tuple[str, ...] = ()
    api_key: str | None = None  # explicit key wins over env vars
    requires_key: bool = True
    headers: dict[str, str] = field(default_factory=dict)
    paused: bool = False  # switched off at runtime (dashboard); routing treats it as having no key

    def resolve_key(self) -> str | None:
        if self.api_key:
            return self.api_key
        for var in self.api_key_env:
            value = os.environ.get(var)
            if value:
                return value
        return None

    @property
    def configured(self) -> bool:
        return not self.requires_key or bool(self.resolve_key())


@dataclass
class Model:
    """One routable model. Costs are USD per 1M tokens."""

    id: str
    provider: str
    name: str = ""
    provider_model_id: str | None = None
    input_cost: float = 0.0
    output_cost: float = 0.0
    context_window: int = 128_000
    max_output_tokens: int = 8_192
    tools: bool = True
    vision: bool = False
    json_mode: bool = True
    latency_ms: int = 1_000
    quality: dict[str, float] = field(default_factory=dict)
    drop_params: tuple[str, ...] = ()
    enabled: bool = True
    # "responses": send tool requests to OpenAI's /v1/responses (GPT-5.6 / 6.x refuse function
    # tools with reasoning on /v1/chat/completions)
    tools_api: str = "chat"
    # False: the model answers 400 to tool_choice "required" or a named tool
    forced_tools: bool = True
    # requests with more input tokens than this pay the long-context rates (0: one flat price)
    long_context_over: int = 0
    long_input_cost: float = 0.0
    long_output_cost: float = 0.0
    # announced price changes: {"from": "YYYY-MM-DD", "input_cost": ..., "output_cost": ...}
    price_changes: tuple[dict[str, Any], ...] = ()

    @property
    def upstream_id(self) -> str:
        return self.provider_model_id or self.id

    def quality_for(self, task: str) -> float:
        q = self.quality
        return float(q.get(task, q.get("general", 0.5)))

    def prices(self, input_tokens: int = 0, on: date | None = None) -> tuple[float, float]:
        """(input, output) USD per 1M tokens for a request of this size on ``on`` (default: today, UTC)."""
        base_in, base_out = self.input_cost, self.output_cost
        long_in, long_out = self.long_input_cost, self.long_output_cost
        if self.price_changes:
            today = (on or datetime.now(timezone.utc).date()).isoformat()
            for change in sorted(self.price_changes, key=lambda c: str(c["from"])):
                if today >= change["from"]:
                    base_in, base_out = change["input_cost"], change["output_cost"]
        if self.long_context_over and input_tokens > self.long_context_over:
            return long_in, long_out
        return base_in, base_out

    def estimate_cost(self, input_tokens: int, output_tokens: int) -> float:
        input_cost, output_cost = self.prices(input_tokens)
        return (input_tokens * input_cost + output_tokens * output_cost) / 1_000_000

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Model:
        known = {f for f in cls.__dataclass_fields__}
        data = {k: v for k, v in d.items() if k in known}
        for key in ("drop_params", "price_changes"):
            if key in data:
                data[key] = tuple(data[key])
        if not data.get("name"):
            data["name"] = data["id"]
        return cls(**data)


def builtin_providers() -> dict[str, Provider]:
    return {
        "openai": Provider(
            "openai",
            os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            api_key_env=("OPENAI_API_KEY",),
        ),
        "anthropic": Provider(
            "anthropic",
            os.environ.get("FLUX_OS_ANTHROPIC_BASE_URL", "https://api.anthropic.com"),
            style="anthropic",
            api_key_env=("ANTHROPIC_API_KEY",),
        ),
        "google": Provider(
            "google",
            "https://generativelanguage.googleapis.com/v1beta/openai",
            api_key_env=("GOOGLE_API_KEY", "GEMINI_API_KEY"),
        ),
        "groq": Provider("groq", "https://api.groq.com/openai/v1", api_key_env=("GROQ_API_KEY",)),
        "mistral": Provider("mistral", "https://api.mistral.ai/v1", api_key_env=("MISTRAL_API_KEY",)),
        "deepseek": Provider("deepseek", "https://api.deepseek.com/v1", api_key_env=("DEEPSEEK_API_KEY",)),
        "openrouter": Provider(
            "openrouter", "https://openrouter.ai/api/v1", api_key_env=("OPENROUTER_API_KEY",)
        ),
        "ollama": Provider(
            "ollama",
            os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434/v1"),
            requires_key=False,
        ),
    }


def builtin_models() -> list[Model]:
    text = resources.files("flux_os").joinpath("models.json").read_text(encoding="utf-8")
    return [Model.from_dict(m) for m in json.loads(text)["models"]]


# keys passed in code (FluxOS(api_keys=...)), kept so error text can be scrubbed of them
EXPLICIT_SECRETS: set[str] = set()


@dataclass
class Catalog:
    providers: dict[str, Provider]
    models: list[Model]
    disabled: frozenset[str] = frozenset()  # FLUX_OS_DISABLE entries
    allow: frozenset[str] = frozenset()  # FLUX_OS_ONLY_MODELS entries

    def pin_blocked(self, model: Model, in_catalog: bool) -> str | None:
        """Why the operator's FLUX_OS_DISABLE / FLUX_OS_ONLY_MODELS forbid pinning ``model``, if they do."""
        if in_catalog:
            return None if model.enabled else "it is switched off by FLUX_OS_DISABLE or FLUX_OS_ONLY_MODELS"
        provider = f"provider:{model.provider}"
        # a pass-through name can arrive as "openai/gpt-4o", "groq/openai/gpt-oss-20b" or "GPT-4o": compare every
        # spelling of the same upstream model, case-insensitively, so a bare FLUX_OS_DISABLE=gpt-4o entry still
        # covers it. That includes the upstream id's last path segment, and the id of any catalog model that
        # is served under the same upstream id (on any provider).
        upstream = model.upstream_id.strip().lower()
        names = {model.id.lower(), upstream, upstream.rsplit("/", 1)[-1], provider}
        names |= {m.id.lower() for m in self.models if m.upstream_id.lower() in names}
        disabled = {d.lower() for d in self.disabled}
        allow = {a.lower() for a in self.allow}
        if names & disabled:
            return "it is switched off by FLUX_OS_DISABLE"
        if allow and not names & allow:
            return "it is not in FLUX_OS_ONLY_MODELS"
        return None

    @classmethod
    def load(cls, api_keys: dict[str, str] | None = None) -> Catalog:
        """Built-in providers and models, plus explicit keys."""
        providers = builtin_providers()
        models = builtin_models()

        disabled = {s.strip() for s in os.environ.get("FLUX_OS_DISABLE", "").split(",") if s.strip()}
        allow = {s.strip() for s in os.environ.get("FLUX_OS_ONLY_MODELS", "").split(",") if s.strip()}

        def _spellings(m: Model) -> set[str]:
            return {m.id.lower(), m.upstream_id.lower(), f"provider:{m.provider}"}

        # entries are matched case-insensitively, by catalog id or upstream id; warn about any that match
        # nothing so a typo doesn't silently leave a model enabled
        known = set().union(*(_spellings(m) for m in models)) | {f"provider:{n}" for n in providers}
        for var, entries in (("FLUX_OS_DISABLE", disabled), ("FLUX_OS_ONLY_MODELS", allow)):
            for entry in sorted(entries):
                if entry.lower() not in known:
                    print(
                        f"flux-os: {var} entry '{entry}' matches no catalog model or provider "
                        "(it still applies to pass-through names of that spelling)",
                        file=sys.stderr,
                    )
        lowered_disabled = {d.lower() for d in disabled}
        lowered_allow = {a.lower() for a in allow}
        for m in models:
            if _spellings(m) & lowered_disabled:
                m.enabled = False
            if lowered_allow and not _spellings(m) & lowered_allow:
                m.enabled = False

        for name, key in (api_keys or {}).items():
            if name in providers:
                providers[name].api_key = key
                if key and len(key) >= 8:
                    EXPLICIT_SECRETS.add(key)  # so sanitize_reason masks it even though it isn't in the env

        return cls(providers=providers, models=models, disabled=frozenset(disabled), allow=frozenset(allow))

    def get(self, model_id: str) -> Model | None:
        for m in self.models:
            if m.id == model_id or m.provider_model_id == model_id:
                return m
        return None

    def available(self) -> list[Model]:
        """Enabled models whose provider has credentials configured and is not paused."""
        return [
            m
            for m in self.models
            if m.enabled and self.providers[m.provider].configured and not self.providers[m.provider].paused
        ]

    def resolve_passthrough(self, model: str) -> Model | None:
        """Build an ad-hoc Model for a name not in the catalog.

        ``provider/model`` picks the provider explicitly (``ollama/llama3.2``,
        ``groq/llama-3.3-70b-versatile``); otherwise well-known prefixes are used.
        """
        if "/" in model:
            prov, _, rest = model.partition("/")
            if prov in self.providers and rest:
                rest = rest.strip()
                if rest:
                    return Model(id=f"{prov}/{rest}", provider=prov, provider_model_id=rest, name=model)
        lowered = model.lower()
        guesses = (
            (("gpt-", "o1", "o3", "o4", "chatgpt-"), "openai"),
            (("claude-",), "anthropic"),
            (("gemini-", "gemma-"), "google"),
            (("mistral-", "codestral", "magistral", "ministral", "pixtral"), "mistral"),
            (("deepseek-",), "deepseek"),
        )
        for prefixes, prov in guesses:
            if lowered.startswith(prefixes):
                openai_reasoning = prov == "openai" and lowered.startswith(
                    ("o1", "o3", "o4", "gpt-5", "gpt-6")
                )
                claude_fixed_sampling = prov == "anthropic" and _CLAUDE_FIXED_SAMPLING.match(lowered)
                drop = ("temperature", "top_p") if openai_reasoning or claude_fixed_sampling else ()
                return Model(id=model, provider=prov, name=model, drop_params=drop)
        return None
