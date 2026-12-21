# What a relation over replied leaves out

  replied: excludes ['booked', 'followups_before_reply', 'meeting_30d', 'outcome', 'replied', 'reply_latency_h', 'reply_sentiment']
  meeting_30d: excludes ['booked', 'followups_before_reply', 'meeting_30d', 'outcome', 'replied', 'reply_latency_h', 'reply_sentiment']

# Which opener goes with a reply: one _relate

  cta=booking_link: 1 mails, rate 1.0, thin True
  cta=specific_slots: 1 mails, rate 1.0, thin True
  opener=apology: 1 mails, rate 1.0, thin True
  opener=event_reference: 1 mails, rate 1.0, thin True
  opener=referral_name: 1 mails, rate 1.0, thin True
  proof=benchmark: 1 mails, rate 1.0, thin True
  cta=call_announce: 1 mails, rate 0.0, thin True
  cta=none: 1 mails, rate 0.0, thin True
  opener=about_us: 1 mails, rate 0.0, thin True
  opener=needs_first: 1 mails, rate 0.0, thin True
  opener=news_hook: 1 mails, rate 0.0, thin True
  opener=other: 1 mails, rate 0.0, thin True
  opener=shared_history: 1 mails, rate 0.0, thin True
  proof=customer_case: 1 mails, rate 0.0, thin True
  proof=number: 1 mails, rate 0.0, thin True
  cta=open_question: 4 mails, rate 0.25, thin True
  proof=none: 6 mails, rate 0.333, thin True
