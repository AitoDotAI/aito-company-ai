# access token, refresh token

active user                       ['works', 'works']
Aito can't be asked               ['error, not a refusal', 'error, not a refusal']
no longer an active user          ['refused', 'refused']
active again, a minute later      ['works', 'works']
disconnected: the remembered answer is dropped True, others keep theirs True
issued before approvals existed   ['refused', 'refused']

# a stored token without an expiry does not stop the start-up list

client accepted: https://claude.ai/api/mcp/auth_callback; registered unknown; unexpired refresh tokens 1; last token <date>
