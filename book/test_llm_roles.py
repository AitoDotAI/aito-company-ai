"""The app's LLM per role, in a declared data zone (Antti, 23.12.2026: personal
and customer data goes to Azure in the EU only).

The assistant (and the routines runner, which uses its loop) and the week-prep
composer each name their Azure deployment: COMPANY_AI_LLM_DEPLOYMENT_ASSISTANT
and COMPANY_AI_LLM_DEPLOYMENT_COMPOSER, each falling back to
COMPANY_AI_LLM_AZURE_DEPLOYMENT. There is no code default deployment.

The data plane can't tell a DataZoneStandard deployment from a GlobalStandard
one: both list as scale_type "standard" (probed 23.12.2026). So the deployment
declares its zone. COMPANY_AI_LLM_DATA_ZONE=eu (Azure only) or =any (an
explicit opt-out, for a deployer without a residency rule). With no
declaration, every LLM call is refused, never quietly sent. describe() is what
the app logs at startup. The live case sends one synthetic prompt, never CRM
content."""

from dataclasses import replace

import booktest as bt

from company_ai import llm
from company_ai.config import Config

AZ = "https://swedencentral.api.cognitive.microsoft.com"


def _azure(**kw) -> Config:
    base = {"llm_provider": "azure", "llm_azure_endpoint": AZ, "llm_azure_deployment": "",
            "llm_deployment_assistant": "", "llm_deployment_composer": "", "llm_data_zone": ""}
    return replace(Config.from_env(), **{**base, **kw})


def _refused(t: bt.TestCaseRun, label: str, cfg: Config, role: str) -> None:
    try:
        llm.make_client(cfg, role)
        raise AssertionError(f"{label}: a client was built")
    except llm.LLMError as e:
        t.tln(f"  {label}: {e}")


def test_each_role_names_its_deployment_and_no_call_leaves_the_declared_zone(t: bt.TestCaseRun) -> None:
    t.h1("A deployment per role, the shared one as fallback")
    cfg = _azure(llm_data_zone="eu", llm_azure_deployment="shared-eu",
                 llm_deployment_assistant="terra-eu")
    for role in ("assistant", "composer"):
        client = llm.make_client(cfg, role)
        t.tln(f"  {role}: {client.deployment}")
    assert llm.make_client(cfg, "assistant").deployment == "terra-eu"
    assert llm.make_client(cfg, "composer").deployment == "shared-eu"

    t.h1("Refused")
    _refused(t, "no zone declared", _azure(llm_azure_deployment="x"), "assistant")
    _refused(t, "zone eu, but the openai provider", _azure(llm_data_zone="eu", llm_provider="openai"), "assistant")
    _refused(t, "zone eu, no deployment for the role", _azure(llm_data_zone="eu"), "composer")
    _refused(t, "an unknown zone", _azure(llm_data_zone="us", llm_azure_deployment="x"), "assistant")
    _refused(t, "an unknown role", _azure(llm_data_zone="eu", llm_azure_deployment="x"), "summariser")

    t.h1("An explicit opt-out still works: zone any, the openai provider")
    other = llm.make_client(_azure(llm_data_zone="any", llm_provider="openai"), "assistant")
    t.tln(f"  {type(other).__name__} model={other.model}")


def test_describe_is_what_startup_logs(t: bt.TestCaseRun) -> None:
    t.h1("Declared and configured")
    for line in llm.describe(_azure(llm_data_zone="eu", llm_azure_deployment="shared-eu",
                                    llm_deployment_assistant="terra-eu")):
        t.tln(f"  {line}")
    t.h1("Not declared")
    lines = llm.describe(_azure(llm_azure_deployment="gpt-5-mini"))
    for line in lines:
        t.tln(f"  {line}")
    assert all("REFUSED" in line for line in lines)


def test_a_synthetic_prompt_reaches_the_eu_luna_deployment(t: bt.TestCaseRun) -> None:
    """Live, once: the booktest env's Azure resource (Sweden Central) and its
    existing DataZone deployment gpt-6-luna. A synthetic prompt only."""
    cfg = Config.from_env()
    if not (cfg.llm_azure_endpoint and cfg.llm_api_key):
        t.tln("SKIPPED: no Azure OpenAI configured in this env")
        return
    cfg = replace(cfg, llm_provider="azure", llm_data_zone="eu",
                  llm_deployment_composer="gpt-6-luna", llm_azure_api_version="2024-10-21")
    client = llm.make_client(cfg, "composer")
    text = client.complete("You answer with one word.", "Reply with the single word: ok", max_tokens=200)
    t.h1("gpt-6-luna answers a synthetic prompt")
    t.tln(f"  deployment {client.deployment}: {text.strip().lower()[:20]!r}")
    assert text.strip()
