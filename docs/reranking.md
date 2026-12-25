# Reranking and the search decision

Every chat turn runs through the local knowledge gateway. Two steps in it can
use a model, and you choose each one for the whole stack in `.env`:

| Step | What it does | Default |
|---|---|---|
| **Reranking** | Orders the excerpts the search found (top 20 + 4 documentation pages) so the best ones reach the model, and drops weak ones | MiniLM, local |
| **Search decision** | On a follow-up message, decides whether to search the knowledge base again or answer from the conversation ("thanks", "yes, run it") | Deterministic rules, local |

## Option 1: local (default)

Nothing to configure, and nothing leaves your machine.

```env
KNOWLEDGE_RERANK_PROVIDER=rerank_http
KNOWLEDGE_RERANK_MODEL=crossencoder_minilm
RERANK_ALLOWED_PROVIDERS=crossencoder_minilm
KNOWLEDGE_REQUERY_PROVIDER=heuristic
```

- Reranking runs a MiniLM cross-encoder in the `rerank` container on CPU.
  Expect up to 1–2 seconds per turn on a 4-core machine.
- Excerpts that MiniLM scores below 0.1 are dropped. An off-topic question
  gets no excerpts instead of the 12 least-bad ones, and the model answers
  from its own knowledge.
- The search decision skips small talk, acknowledgements, accepted offers
  ("yes — run it") and follow-ups that only rework the previous answer. Anything
  with a new term, an error, a version or a question searches again.

## Option 2: Jev (TypeSafe, your own key)

Jev is TypeSafe's hosted decision model. It ranked best in our benchmark
(graded NDCG 0.795 against 0.643 for MiniLM). You need an API key from
TypeSafe.

```env
TYPESAFE_API_KEY=your-key
KNOWLEDGE_RERANK_PROVIDER=jev_noul    # reranking
KNOWLEDGE_REQUERY_PROVIDER=jev_noul   # search decision
```

- **Privacy:** with Jev on, your messages and the retrieved excerpts are sent
  to TypeSafe on every turn (for the search decision: your message, your
  previous message and up to 2,000 characters of the previous answer). That
  is a decision for you as the admin of this stack.
- The two lines are independent: you can use Jev for reranking and keep the
  local search decision, or the other way round.
- Jev returns a probability per excerpt; excerpts below 0.08 are dropped,
  calibrated the same way as MiniLM's 0.1.
- If Jev fails (out of credit, key revoked, offline), reranking falls back to
  MiniLM and the search decision to the local rules for that turn. The chat
  shows a notice, and Jev is retried after 60 seconds.

Apply changes with `docker compose up -d`.

## Option 3: Perplexity's decision model at an EU host (your own key)

`pplx_decider` runs Perplexity's open decision model through Nodion, a German
gateway that uses EU hosts. In our benchmark it ranked as well as Jev (graded
NDCG 0.840) for about a quarter of the price, but it is slower: expect about a
second more per search.

```env
NODION_API_KEY=your-key
KNOWLEDGE_RERANK_PROVIDER=pplx_decider    # reranking
KNOWLEDGE_REQUERY_PROVIDER=pplx_decider   # search decision
```

Your messages and the excerpts go to Nodion and its host. Everything else
works as with Jev: the two lines are independent, and a failed call falls back
to MiniLM and the local rules.

## Option 4: no reranking

For very small hosts:

```env
KNOWLEDGE_RERANK_PROVIDER=none
```

and stop the container with `docker compose stop rerank`. Excerpts then come
in search order, and no minimum score applies, so every question gets 12.

## Tuning

| Variable | Default | Effect |
|---|---|---|
| `KNOWLEDGE_MIN_RERANK_SCORE` | built-in (`crossencoder_minilm=0.1`, `jev_noul=0.08`, `pplx_decider=0.05`) | Minimum raw score. `name=value,...` per model, a bare number for every model, or `off` |
| `KNOWLEDGE_RERANK_FALLBACK_PROVIDER` | `rerank_http` | What serves when the configured reranker fails; `none` = search order |
| `KNOWLEDGE_RERANK_FAIL_COOLDOWN` | `60` | Seconds a failed reranker is skipped |
| `KNOWLEDGE_REQUERY_FALLBACK` | `heuristic` | What decides when Jev's search decision fails; `none` = always search |
| `REQUERY_SKIP_THRESHOLD` | the value calibrated for the Jev version | Jev search decision: skip only when Jev is at least this sure |

## GPU rerankers

The gateway can also use Qwen3-Reranker-4B (better than MiniLM, ~2 s per turn
on a 12 GB NVIDIA card). The published `rerank-service` image ships CPU-only
PyTorch, so this needs a CUDA build of the image and is not a one-line switch
yet. It also has no calibrated minimum score, so every question gets 12
excerpts.
