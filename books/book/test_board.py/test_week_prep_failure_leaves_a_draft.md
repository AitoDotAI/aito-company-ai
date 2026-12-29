# the run fails: it still raises, and the week's draft says so

raised LLM fake-1 -> 400: string too long
week-prep-plan-2026-06-17.md: '# FAILED: no week-prep (plan) was written\n\nLLMError: LLM fake-1 -> 400: string too long\n'

# a later good run replaces the note

ok
['week-prep-plan-2026-06-17.md'], failed: False

# a failed rerun doesn't overwrite a good draft

raised LLM fake-1 -> 400: string too long
week-prep-plan-2026-06-17-failed.md: failed=True
week-prep-plan-2026-06-17.md: failed=False
