# Declared and configured

  assistant: azure swedencentral.api.cognitive.microsoft.com deployment terra-eu, data zone eu
  composer: azure swedencentral.api.cognitive.microsoft.com deployment shared-eu, data zone eu

# Not declared

  assistant: azure swedencentral.api.cognitive.microsoft.com deployment gpt-5-mini, data zone unset — REFUSED: COMPANY_AI_LLM_DATA_ZONE is unset: declare 'eu' for an Azure DataZoneStandard EU deployment, or 'any' to opt out explicitly
  composer: azure swedencentral.api.cognitive.microsoft.com deployment gpt-5-mini, data zone unset — REFUSED: COMPANY_AI_LLM_DATA_ZONE is unset: declare 'eu' for an Azure DataZoneStandard EU deployment, or 'any' to opt out explicitly
