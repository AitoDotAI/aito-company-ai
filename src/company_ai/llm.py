"""The app's LLM, abstracted behind a provider.

A language model runs inside the app in exactly two places — the board
composer (`board.py`) and the dashboard assistant (`assistant.py`) — both
held to the repo's invariants:

  - Rule 2 stays intact: the LLM never scores, ranks, predicts, or weights.
    Every number it surfaces is one Aito already produced. The composer turns
    Aito outputs into prose; the assistant chooses which Aito-backed tool to
    call and narrates the result. Neither computes inference.
  - The provider is swappable by env alone (Config.llm_*), so gpt-5-mini for
    testing becomes a high-end model later with no code change. The seam for
    an Anthropic/Claude provider is marked below.
  - No silent failure (rule 3): a missing key or a non-200 raises loudly.

Two surfaces on each client: `complete(system, user)` (one-shot prose, the
composer) and `chat(messages, tools)` (returns the raw assistant message,
which may carry tool_calls — the assistant's agent loop drives the rounds).
"""

from dataclasses import dataclass
from typing import Protocol

import requests

from .config import Config


class LLMError(RuntimeError):
    pass


class LLMClient(Protocol):
    model: str

    def complete(self, system: str, user: str, max_tokens: int = 2000) -> str:
        ...

    def chat(self, messages: list[dict], tools: list[dict] | None = None,
             max_tokens: int = 1024) -> dict:
        ...


def _messages(system: str, user: str) -> list[dict]:
    return [{"role": "system", "content": system},
            {"role": "user", "content": user}]


def _message(response: requests.Response, label: str) -> dict:
    """The assistant message dict (role/content/tool_calls), or raise loudly."""
    if response.status_code != 200:
        raise LLMError(f"LLM {label} -> {response.status_code}: {response.text[:300]}")
    return response.json()["choices"][0]["message"]


def _body(messages: list[dict], tools: list[dict] | None, max_tokens: int,
          model: str | None, tools_reasoning_effort: str = "") -> dict:
    body = {"messages": messages, "max_completion_tokens": max_tokens}
    if model:
        body["model"] = model
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"
        # gpt-6 on Azure refuses function tools in chat/completions unless this
        # is "none"; gpt-5-mini doesn't accept "none". So: only when configured.
        if tools_reasoning_effort:
            body["reasoning_effort"] = tools_reasoning_effort
    return body


REASONING_EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh")


@dataclass
class OpenAICompatClient:
    """Vanilla OpenAI (or any Bearer-auth, /chat/completions-compatible
    gateway). The default base_url is OpenAI's API. NOT for Azure — Azure uses
    a deployment URL and an api-key header; see AzureOpenAIClient."""

    api_key: str
    model: str
    base_url: str = "https://api.openai.com/v1"
    tools_reasoning_effort: str = ""

    def _url(self) -> str:
        return f"{self.base_url.rstrip('/')}/chat/completions"

    def _send(self, body: dict) -> dict:
        if not self.api_key:
            raise LLMError("no LLM api key: set COMPANY_AI_LLM_API_KEY in the env file "
                           "(the LLM surfaces need it; Aito access is separate)")
        response = requests.post(self._url(),
                                 headers={"Authorization": f"Bearer {self.api_key}"},
                                 json=body, timeout=120)
        return _message(response, self.model)

    def complete(self, system: str, user: str, max_tokens: int = 2000) -> str:
        return self._send(_body(_messages(system, user), None, max_tokens, self.model))["content"]

    def chat(self, messages: list[dict], tools: list[dict] | None = None,
             max_tokens: int = 1024) -> dict:
        return self._send(_body(messages, tools, max_tokens, self.model, self.tools_reasoning_effort))


@dataclass
class AzureOpenAIClient:
    """Azure OpenAI. Differs from vanilla OpenAI in three ways: the model is
    addressed by *deployment* in the URL, auth is an `api-key` header (not a
    Bearer token), and the api-version is a required query param. Endpoint is
    the resource/region URL, e.g.
    https://<region>.api.cognitive.microsoft.com or
    https://<resource>.openai.azure.com."""

    api_key: str
    endpoint: str
    deployment: str
    api_version: str
    model: str = ""   # label only (the deployment selects the model)
    tools_reasoning_effort: str = ""   # sent with tool calls only (see _body)

    @property
    def url(self) -> str:
        return (f"{self.endpoint.rstrip('/')}/openai/deployments/{self.deployment}"
                f"/chat/completions?api-version={self.api_version}")

    def _send(self, body: dict) -> dict:
        if not self.api_key:
            raise LLMError("no Azure OpenAI key: set COMPANY_AI_LLM_API_KEY (or "
                           "REACT_APP_OPENAI_MODEL_API_KEY) in the env file")
        if not (self.endpoint and self.deployment):
            raise LLMError("Azure OpenAI needs an endpoint and a deployment "
                           "(REACT_APP_OPENAI_MODEL_URL / _DEPLOYMENT)")
        response = requests.post(self.url, headers={"api-key": self.api_key},
                                 json=body, timeout=120)
        return _message(response, self.deployment or self.model)

    def complete(self, system: str, user: str, max_tokens: int = 2000) -> str:
        # Azure selects the model by deployment, so no model in the body.
        return self._send(_body(_messages(system, user), None, max_tokens, None))["content"]

    def chat(self, messages: list[dict], tools: list[dict] | None = None,
             max_tokens: int = 1024) -> dict:
        return self._send(_body(messages, tools, max_tokens, None, self.tools_reasoning_effort))


# Seam for the high-end swap: an Anthropic provider with the same
# .complete(system, user) signature. Add it here and set
# COMPANY_AI_LLM_PROVIDER=anthropic; nothing else changes.


ROLES = ("assistant", "composer")
DATA_ZONES = ("eu", "any")
_AZURE = ("azure", "azure-openai")


def deployment_for(config: Config, role: str) -> str:
    """The Azure deployment a role uses: its own, else the shared one. No default."""
    if role not in ROLES:
        raise LLMError(f"unknown LLM role {role!r}; have {ROLES}")
    own = {"assistant": config.llm_deployment_assistant,
           "composer": config.llm_deployment_composer}[role]
    return own or config.llm_azure_deployment


def _refusal(config: Config, role: str) -> str | None:
    """Why this role may not call its LLM, or None. CRM content reaches the LLM
    (the assistant's tools, the composer's inputs), so the zone is declared and
    checked before any call (Antti, 23.12.2026: personal data to Azure EU only)."""
    zone, provider = config.llm_data_zone, config.llm_provider.lower()
    if zone not in DATA_ZONES:
        return (f"COMPANY_AI_LLM_DATA_ZONE is {zone or 'unset'}: declare 'eu' for an Azure "
                "DataZoneStandard EU deployment, or 'any' to opt out explicitly")
    if zone == "eu" and provider not in _AZURE:
        return f"data zone 'eu' needs the Azure provider, not {config.llm_provider!r}"
    if zone == "eu" and not deployment_for(config, role):
        return (f"no Azure deployment for the {role}: set COMPANY_AI_LLM_DEPLOYMENT_"
                f"{role.upper()} or COMPANY_AI_LLM_AZURE_DEPLOYMENT")
    return None


def describe(config: Config) -> list[str]:
    """One line per role: what the app would call, or why it refuses. Logged at
    startup, so the deployment in use is on record."""
    from urllib.parse import urlparse
    lines = []
    for role in ROLES:
        why = _refusal(config, role)
        if config.llm_provider.lower() in _AZURE:
            target = (f"azure {urlparse(config.llm_azure_endpoint).hostname or '?'} "
                      f"deployment {deployment_for(config, role) or '?'}")
        else:
            target = f"{config.llm_provider} model {config.llm_model}"
        lines.append(f"{role}: {target}, data zone {config.llm_data_zone or 'unset'}"
                     + (f" — REFUSED: {why}" if why else ""))
    return lines


def make_client(config: Config, role: str = "assistant") -> LLMClient:
    """Build `role`'s LLM from config. Refused (LLMError) outside a declared
    data zone, for an unknown role or provider, or with no deployment."""
    if role not in ROLES:
        raise LLMError(f"unknown LLM role {role!r}; have {ROLES}")
    why = _refusal(config, role)
    if why:
        raise LLMError(f"the {role}'s LLM is refused: {why}")
    effort = config.llm_tools_reasoning_effort
    if effort and effort not in REASONING_EFFORTS:
        raise LLMError(f"COMPANY_AI_LLM_TOOLS_REASONING_EFFORT {effort!r}: one of {REASONING_EFFORTS}")
    provider = config.llm_provider.lower()
    if provider in _AZURE:
        return AzureOpenAIClient(
            api_key=config.llm_api_key,
            endpoint=config.llm_azure_endpoint,
            deployment=deployment_for(config, role),
            tools_reasoning_effort=effort,
            api_version=config.llm_azure_api_version,
            model=config.llm_model,
        )
    if provider in ("openai", "openai-compat", "gpt"):
        return OpenAICompatClient(
            api_key=config.llm_api_key,
            model=config.llm_model,
            base_url=config.llm_base_url or "https://api.openai.com/v1",
            tools_reasoning_effort=effort,
        )
    raise LLMError(
        f"unknown LLM provider {config.llm_provider!r}; supported: azure, openai "
        "(add an Anthropic provider in llm.py to swap to a high-end model)")
