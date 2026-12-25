# A deployment per role, the shared one as fallback

  assistant: terra-eu
  composer: shared-eu

# Refused

  no zone declared: the assistant's LLM is refused: COMPANY_AI_LLM_DATA_ZONE is unset: declare 'eu' for an Azure DataZoneStandard EU deployment, or 'any' to opt out explicitly
  zone eu, but the openai provider: the assistant's LLM is refused: data zone 'eu' needs the Azure provider, not 'openai'
  zone eu, no deployment for the role: the composer's LLM is refused: no Azure deployment for the composer: set COMPANY_AI_LLM_DEPLOYMENT_COMPOSER or COMPANY_AI_LLM_AZURE_DEPLOYMENT
  an unknown zone: the assistant's LLM is refused: COMPANY_AI_LLM_DATA_ZONE is us: declare 'eu' for an Azure DataZoneStandard EU deployment, or 'any' to opt out explicitly
  an unknown role: unknown LLM role 'summariser'; have ('assistant', 'composer')

# An explicit opt-out still works: zone any, the openai provider

  OpenAICompatClient model=gpt-5-mini
