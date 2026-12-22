"""When the semantic signal is off, search says why (td-20261122125152890168).

The kind=doc vector search returned 0 hits on the booktest env (22.11), and
the book couldn't tell why: `_vector_candidates` turned an embeddings failure
into [], which looks exactly like "nothing is near". Now the failure is named.
A direct call raises SemanticUnavailable with the cause. ranked() still falls
back to text-match (docs/23), but it reports `semantic_unavailable` with the
reason, so the agent and the books can see it. A fake embedder stands in for
Azure, so this runs without an embeddings deployment. Requires a running Aito
instance."""

import json

import booktest as bt

from company_ai import loaders, schema, search
from company_ai.aito import AitoClient
from company_ai.config import SEED_DIR, Config


def _client() -> AitoClient:
    config = Config.from_env()
    return AitoClient(config.instance_url, config.api_key)


def _flat(texts: list[str]) -> list[list[float]]:
    """a deterministic stand-in: the same unit vector for every text"""
    return [[1.0] + [0.0] * (schema.EMBED_DIM - 1) for _ in texts]


def _down(texts: list[str]) -> list[list[float]]:
    raise RuntimeError("embeddings -> 429: rate limited")


def _seed(client: AitoClient) -> None:
    loaders.create_schema(client)
    loaders.load_companies(client, SEED_DIR)
    loaders.load_rolodex(client, SEED_DIR)
    loaders.load_deals(client, SEED_DIR)
    loaders.load_documents(client, SEED_DIR)
    loaders.clear_table(client, "facts")


def test_an_embeddings_failure_is_named_not_an_empty_page(t: bt.TestCaseRun) -> None:
    client = _client()
    _seed(client)
    stats = search.build_index(client, embed=_flat)
    t.h1(f"index built with a stand-in embedder: {stats['vectors']} vectors")

    t.h1("A direct call: the failure raises, with its cause")
    try:
        search._vector_candidates(client, _down, "ideal customer profile", "doc", 10)
        raise AssertionError("an embeddings failure came back as a page of hits")
    except search.SemanticUnavailable as e:
        t.tln(f"  SemanticUnavailable: {e}")
        assert "429" in str(e)

    t.h1("ranked(): text-match still answers, and says the semantic signal is off")
    out = search.ranked(client, "ideal customer profile", kind="doc", top_n=3, embed=_down).derived
    t.tln(f"  hits: {[h['title'] for h in out['hits']]}")
    t.tln(f"  semantic: {out['semantic']}, semantic_unavailable: {out['semantic_unavailable']}")
    assert out["hits"] and out["semantic"] is False
    # a reason code only: a provider's message can carry its endpoint, deployment or
    # request details, so it stays in the server log (CPO review of #114)
    assert out["semantic_unavailable"] == "embeddings_failed:RuntimeError"
    assert "429" not in json.dumps(out) and "rate limited" not in json.dumps(out)

    t.h1("With the embedder up, nothing is reported")
    ok = search.ranked(client, "ideal customer profile", kind="doc", top_n=3, embed=_flat).derived
    t.tln(f"  semantic: {ok['semantic']}, semantic_unavailable: {ok['semantic_unavailable']}")
    assert ok["semantic"] is True and ok["semantic_unavailable"] is None


def test_no_vector_index_is_named_too(t: bt.TestCaseRun) -> None:
    client = _client()
    _seed(client)
    search.build_index(client)                      # no embedder: no search_vectors
    client.delete_table("search_vectors")
    out = search.ranked(client, "ideal customer profile", kind="doc", top_n=3, embed=_flat).derived
    t.h1("Embeddings configured, but the vector index was never built")
    t.tln(f"  semantic: {out['semantic']}, semantic_unavailable: {out['semantic_unavailable']}")
    assert out["semantic"] is False and out["semantic_unavailable"] == "no_vector_index"
    none = search.ranked(client, "ideal customer profile", kind="doc", top_n=3).derived
    t.h1("No embeddings configured: text-match by design, nothing to report")
    t.tln(f"  semantic_unavailable: {none['semantic_unavailable']}")
    assert none["semantic_unavailable"] is None
