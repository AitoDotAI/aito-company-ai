# index built with a stand-in embedder: 353 vectors


# A direct call: the failure raises, with its cause

  SemanticUnavailable: embeddings call failed: RuntimeError: embeddings -> 429: rate limited

# ranked(): text-match still answers, and says the semantic signal is off

  hits: ['Ideal customer profile', 'Q3 content calendar']
  semantic: False, semantic_unavailable: embeddings call failed: RuntimeError: embeddings -> 429: rate limited

# With the embedder up, nothing is reported

  semantic: True, semantic_unavailable: None
