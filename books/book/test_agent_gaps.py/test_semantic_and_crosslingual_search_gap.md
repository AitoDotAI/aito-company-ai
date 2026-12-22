# current text-match search over the (English) documents

  [English, direct        ] 'ideal customer profile'
      -> 2 hits: ['Ideal customer profile', 'Q3 content calendar']
  [French, same intent     ] 'quels prospects contacter'
      -> 0 hits: []
  [Paraphrase (retention)  ] 'reducing churn and keeping customers'
      -> 10 hits: ['Ideal customer profile', 'Q3 content calendar', 'Genco account plan', 'Nakatomi OÜ — account plan', 'What we learned losing ERP deals', 'Slate OÜ — discovery call', 'Predictive database positioning', 'R&D roadmap themes', 'Mooby Ab — technical evaluation', 'Pymt Oy — renewal risk']
  [Synonym (GTM)           ] 'go-to-market plan'
      -> 7 hits: ['Genco account plan', 'Ideal customer profile', 'Nakatomi OÜ — account plan', 'Daily note — Genco pilot kickoff', 'Nimbus OÜ — quarterly review', 'Pymt Oy — renewal risk', 'What we learned losing ERP deals']

# the same requests with Aito's score: an order between near-equal scores is a tie

  [English, direct        ] Ideal customer profile=17.1, Q3 content calendar=3.53
  [French, same intent     ] 
  [Paraphrase (retention)  ] Ideal customer profile=5.75, Q3 content calendar=3.53, Genco account plan=3.2, Nakatomi OÜ — account pl=2.07, What we learned losing E=1.91
  [Synonym (GTM)           ] Genco account plan=2.94, Ideal customer profile=2.11, Nakatomi OÜ — account pl=2.04, Daily note — Genco pilot=1.54, Nimbus OÜ — quarterly re=1.4

# the gap, made concrete

a clear French intent returns 0 results (semantics lost in translation)
a paraphrase returns 10 of 13 docs (token overlap on common words, no relevance)
