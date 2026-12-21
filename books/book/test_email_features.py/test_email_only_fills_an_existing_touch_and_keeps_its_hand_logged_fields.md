# Email-only: a held touch gets its email columns, nothing else

rows read: 2
new: 1   changed: 1   unchanged: 0
  ~ log-20260506090000-sc002: ['attachments', 'cta', 'email_context', 'first_touch_to_person', 'images_inline', 'link_targets', 'links', 'meeting_30d', 'opener', 'paragraphs', 'personalisation', 'phone_in_mail', 'proof', 'replied', 'reply_latency_h', 'slots_offered', 'subject_style', 'touch_no_in_thread', 'value_prop', 'words']
APPLIED. resequenced: {'touches_updated': 1, 'contacts_updated': 0, 'deals_updated': 0}
  kept: {"hook": "their ERP move", "notes": "asked for pricing", "next_action": "send pricing", "next_action_due": "2026-05-08", "source": "warm", "outcome": "reply"}
  filled: opener=news_hook, replied=True, reply_latency_h=3.0

# A label that contradicts the STORED outcome is refused

rows read: 1
REFUSED — 1 problem(s); nothing written:
  replied=true contradicts outcome 'no_reply' (stored outcome 'no_reply', channel 'email')  (line 2)
