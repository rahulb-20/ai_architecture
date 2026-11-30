# Day 52 — Revision: Model Serving & Gateways + Agent Memory

> Part of the [GenAI Architect study path](../../README.md) · Revision drill · [Original interactive pack](https://claude.ai/artifact/D9mXkh1ifARPphEAbtmNuF)

Day 52 · Revision drill · Mon 30 Nov 2026

# Model serving and gateways + agent memory

Revisits Day 23 and Day 19. Gateways were last drilled on Days 31 and 42 (quotas, fallback, supply chain). Memory was last drilled on Days 35 and 43 (checkpointer against store, stale and poisoned memories). Today joins them in one review question: the assistant is about to remember people, so every prompt becomes personal, and prompt caches, replica routing and response caches all depend on prompts being shared. You get a two-minute recap, 8 hard questions with model answers, one design scenario and a 60 to 75 minute lab that runs offline on your laptop.

JD lines covered: agentic frameworks (memory) · CI/CD and productionization (model endpoints, scaling, cost controls) · multi-provider LLM integration · evaluation (latency and cost) · HLD/LLD, NFRs, decision logs, cost estimates.

## Two-minute recap: what is current

### Model serving and gateways (Day 23)

- **vLLM is still 0.34.0** on PyPI (16 Nov 2026, Python 3.11 to 3.14). Nothing newer since Day 42. It needs Linux or WSL2, and today's lab does not use it.
- **vLLM prefix caching hashes blocks in a chain.** Each block's hash covers its parent hash, its tokens and "extra hashes": LoRA IDs, multimodal input hashes and cache salts. Only full blocks are cached. The default hash is sha256 since v0.11.
- **`cache_salt` is the tenant-isolation control.** Requests share cached blocks only when they carry the same salt. The docs give timing attacks in multi-tenant serving as the reason.
- **llm-d routes on the cache.** Its endpoint picker is built on the Kubernetes Gateway API Inference Extension. The default profile is `prefix-cache-scorer` plus `queue-scorer`, with the prefix scorer weighted higher. It also sends some requests away from the warm pod on purpose.
- **The number people quote for it** comes from Red Hat's June 2026 article: 8 vLLM replicas on 16 H100s, Qwen3-32B, a synthetic shared-prefix workload at 60 requests a second. TTFT went from 35 seconds to 120 ms and throughput rose 151%. It is a vendor benchmark on a workload chosen to show the effect. Quote it with the setup.
- **LiteLLM is at 1.111.1** (29 Nov 2026). 1.108 (4 Nov) is the first LTS line. Two releases changed defaults you may rely on:
    - 1.108.0: `enforce_fallback_model_access` is now true, so a fallback to a model the caller may not use is skipped.
    - 1.109.0: the disk cache backend is removed and a config that names it stops the proxy at startup. `enable_pre_call_checks` no longer stops at rpm. A hard cap needs `optional_pre_call_checks: ["enforce_model_rate_limits"]`. Deployments gain daily `rpd` and `tpd` limits.
- **Anthropic prompt caching.** The prefix order is tools, system, messages. Up to 4 breakpoints. The TTL is 5 minutes, refreshed on every hit, with a 1 hour option. A write costs 1.25x the input price (2x for 1 hour) and a read costs 0.1x, less on the newest models. The minimum cacheable prompt is 512 to 4,096 tokens depending on the model. A shorter prompt is processed uncached and returns no error.
- **OpenAI prompt caching is automatic.** For GPT-5.6 and later the guide gives a 1,024-token minimum, a 30 minute default TTL with a 12 hour option, reads at 0.1x and writes at 1.25x or 2.5x. Older models use `prompt_cache_key`, with guidance of about 15 requests a minute per key before requests overflow to a cold machine. I read this page through a summary, so check the figures before you quote them.
- **watsonx.ai Model Gateway is still beta** and IBM Cloud only. It is OpenAI-compatible and lists multi-provider routing, load balancing, token-bucket rate limits per tenant, provider or model, and access policies. Its SDK page lists no caching feature.

### Agent memory (Day 19)

- **LangGraph is unchanged since Day 43:** `langgraph` 1.2.24 (20 Nov 2026) and `langgraph-checkpoint-postgres` 3.2.1 (14 Nov 2026).
- **The store API in the current docs:** memories are JSON documents under a namespace tuple and a key. `store.put(namespace, key, value, index=[...])` writes one and `store.search(namespace, query=..., limit=3)` reads. A node declares `runtime: Runtime[Context]` and uses `runtime.store`.
- **Production stores named in the docs:** PostgresStore, MongoDBStore, RedisStore and UpstashStore. `InMemoryStore` is for tests.
- **Two write modes, in the docs' words: "in the hot path" and "in the background".** Hot path gives immediate, visible memories and costs latency and attention. Background costs nothing on the request and raises the question of when to run it.
- **Profile or collection.** A profile is one JSON document that is rewritten and gets error-prone as it grows. A collection is many small documents with better recall and harder updates and deletes.
- **LangMem has now gone 13 months without a release** (0.0.30, 27 Oct 2025). Others on PyPI today: `mem0ai` 2.2.1 (25 Sep 2026), `graphiti-core` 0.32.1 (24 Nov 2026), `letta` 0.34.12 (12 Oct 2026).
- **LongMemEval is the benchmark to name.** 500 questions over five abilities: information extraction, multi-session reasoning, temporal reasoning, knowledge updates and abstention. Its abstract reports a 30% accuracy drop for commercial assistants and long-context models across sustained interactions.

## The picture to draw: where memory sits in the prompt

Draw this when someone says "and now it should remember the user". Each bar is one prompt on the turn after the agent saved a memory. The percentages are the cached share of all input tokens in today's lab.

![Four prompt layouts drawn as bars: clock first, memory first, static first, and memory frozen for the session, with the cached share of input tokens for each.](diagrams/fig-1.svg)

A prefix cache stops at the first token that differs. Whatever changes most often has to sit last.

## Trade-offs: prompt layout, write path, routing

Figures come from the lab: 300 users, 8 turns each, 3,072 static tokens, 512 memory tokens. Replace them with your own.

| Option | Pick it when | How it fails | Cost and latency |
|---|---|---|---|
| Clock or request ID at the top | Never | Every request is a cache write and nothing is ever read | 0.0% cached. Input costs 1.25x what it would with caching off |
| Memory before the static prompt | Never on a shared platform | Users share nothing, and one memory write drops that user's whole prefix | 55.2% cached, cost index 0.62 |
| Static first, live memory second | Memory must be current on every turn, for example a consent flag | Each memory write drops the memory block and all history after it | 84.9% cached, cost index 0.27 |
| Static first, memory frozen at session start, new memories appended | The default for a chat assistant | The memory block is stale for one session. A deletion must still take effect at once | 90.6% cached, cost index 0.21 |
| Hot-path memory write | The user said "remember this" and expects a confirmation | One more model call on the turn, and the agent decides while busy with the task | $10,297 a month in the lab model |
| Background memory write | Everything else | Lag before other threads see it. A crashed job loses memories unless the queue is durable | $1,668 a month in the lab model |

| Routing policy (self-hosted) | Pick it when | How it fails | Lab result |
|---|---|---|---|
| Round robin | Prompts share nothing, or one replica | A user's prefix is on the chosen replica about one time in N | 79.9% cached, TTFT mean 272 ms, p95 600 ms |
| Sticky by `user % N` | Fixed replica count | Adding a replica moves 80% of users (4 to 5) and their caches stay behind | 92.4% cached. Running sessions drop to 85.5% after scale-out |
| Longest cached prefix only | Never alone | Every request follows the cache to one replica. A new replica gets no traffic | 92.9% cached, and 100% of requests on one replica |
| Prefix plus load | The default. This is the llm-d profile | Needs cache state from each replica, and tuning of the two weights | 93.0% cached, TTFT mean 121 ms, new replica takes 17.3% |

## 8 hard questions

Answer each aloud in under 90 seconds before you read the model answer. Q1, Q3, Q4 and Q7 are serving and gateways. Q2, Q6 and Q8 are memory. Q5 is both.

### Q1. Your copilot's input bill rose about 25% in the week the team switched prompt caching on. What happened and how do you prove it? (Day 23 · caching)

Something that changes on every request sits at the top of the prompt. The usual causes are a timestamp in the system prompt, a request ID, or a per-user memory block placed before the tool definitions.

A prefix cache matches from the first token and stops at the first difference. With a clock on line one, no request matches any earlier one. Every request is then a cache write at 1.25x the input price and no request is a read at 0.1x. In the lab that layout has a cost index of exactly 1.25.

Proof is in the usage fields the provider already returns:

- `cache_creation_input_tokens` is large on every call.
- `cache_read_input_tokens` is zero or close to it.

Put the ratio of read tokens to total input tokens on the gateway dashboard, per route. It is the one number that tells you the layout is right.

The fix is ordering. Tools and the system prompt first, because every user shares them. Then the per-user block. Then history. The clock goes in the last user message or in a tool. In the lab the same content reordered goes from cost index 1.25 to 0.21.

Also check the minimum length. A prompt under the model's minimum is not cached and no error is returned, so a short prompt with caching "on" looks the same as a broken one.

To the CFO: "We were paying a surcharge to store work we never reused. We moved one line and the surcharge became a discount."

### Q2. Where does long-term memory go in the prompt, and what happens when the agent saves a memory in the middle of a session? (Day 19 · placement)

After everything shared and before the conversation. And the copy in the prompt should not change during the session.

If the memory block is live, each save rewrites it. Every token after it, which is the whole conversation, stops matching the cache. In the lab that costs about six points of cached share: 84.9% with a live block and 90.6% with a frozen one.

The frozen layout works like this:

- At session start, read the user's memories from the store and render one block. Keep it byte-for-byte identical for the session. Sort the items, because a different order is a different prefix.
- When a memory is saved mid-session, write it to the store and append one short line to the tail of the conversation. The prefix is untouched.
- The next session renders a new snapshot.

The model loses nothing within the session. The fact that caused the save is already in the conversation, a few turns up.

Two exceptions, and I would name them before the reviewer does:

- **A deletion or a withdrawn consent applies at once.** Re-render the block and pay the cache miss. Correctness beats cost here.
- **A fact another session changed.** If the user has two sessions open, the frozen one is stale until it ends. For a chat assistant that is acceptable. For an agent that acts on the fact, read it from the store through a tool at the moment of use.

### Q3. You self-host Granite on vLLM with four replicas behind a round-robin. Prefix caching is on in every replica and TTFT p95 is still poor. Why? (Day 23 · routing)

The cache is per replica and the load balancer does not know that. A user's conversation was prefilled on one replica. The next turn lands on that replica about one time in four. On the other three, only the shared static prompt is warm and the user's memory and history are computed again.

In the lab, round robin reaches 79.9% cached with a TTFT p95 of 600 ms. Routing that follows the prefix reaches 93% with a p95 of 184 ms.

The fix is cache-aware routing, and it has a failure mode I would raise myself. If the router only follows the longest cached prefix, every request goes where the cache is. In the lab that policy sends 100% of requests to one replica. The cached share looks excellent and the queue on that replica is the outage. My lab does not model queueing, so its TTFT for that row is flattering.

So the score needs two terms: how much of the prefix a replica holds, and how busy it is. That is the default llm-d profile, `prefix-cache-scorer` weighted above `queue-scorer`. Two details matter:

- **When no replica holds anything user-specific,** only the shared prompt is at stake. Send the request to the quietest replica.
- **Explore a little.** llm-d routes some requests away from the warm pod on purpose and breaks affinity when the warm pod's predicted latency is much worse.

For multi-tenant serving I would add `cache_salt` per tenant, so one tenant cannot learn another's prompts from response timing. That reduces sharing across tenants, which is the intent.

### Q4. At 10:00 the autoscaler adds a fifth replica. For the next five minutes TTFT gets worse. Why, and what do you change? (Day 23 · scale-out)

Two things happen at once.

**Sessions move.** With `user % N` routing, changing N from 4 to 5 moves every user whose two remainders differ. Only 4 in 20 stay put, so 80% of running sessions land on a replica that has never seen them. In the lab their cached share falls to 85.5%, against 94.4% for prefix-aware routing, which leaves a running session where its cache is.

**The new replica is cold.** It has the model in memory and nothing in its KV cache. Its first requests pay full prefill for the shared prompt too.

What I change:

- **Route by prefix, or at least by consistent hashing.** Adding one of five replicas should move about a fifth of the keys.
- **Warm before ready.** The readiness check sends the static prompt once, so the shared prefix is cached before the replica takes traffic.
- **Scale earlier.** Scale on queue depth or time in queue, the Day 25 answer, because a replica that arrives at the peak takes minutes to load weights.
- **Treat scale-down as cache loss.** Drain a replica and prefer removing the one holding the least active prefix.

The line for the NFR table: TTFT targets are stated for steady state and for the five minutes after a scale event, separately.

### Q5. The response cache hits 60% in test. Security review blocks it for the memory-enabled assistant. What did they find, and what do you build? (Days 19 and 23 · response cache)

The cache key is the question. Once answers depend on memory, two users asking the same question should get different answers, and the cache gives the second user the first user's.

In the lab, a key of the question alone hits 98.9% of the time and serves 519 answers that belonged to someone else. A semantic cache is worse than an exact one here, because "what's my leave balance" and "how much leave do I have" also collide.

Adding the user to every key fixes the leak and ruins the cache: 12.1% hit rate, because policy questions are no longer shared.

The design is a scope decided at write time:

- The agent records whether the answer read memory, a user-scoped tool or an ACL-filtered document.
- If it did, the entry is stored under the user. If not, under a public scope. The default when unsure is private.
- A lookup checks the public scope, then the user's own.

In the lab that gives 73.1% with no wrong-user answers. For ACL-filtered retrieval the scope is the set of groups, not the user.

I would also separate the two caches in the review, because they get confused. A prompt cache reuses computation and the model still generates a fresh answer, so it cannot return another user's text. A response cache returns stored text. Only the second can leak content. The first can leak through timing, which is what `cache_salt` and provider-side organisation isolation are for.

### Q6. Do memories get written in the hot path or in the background? Decide for the 50k-employee assistant, with numbers. (Day 19 · write path)

Background by default, hot path only when the user asks.

The LangGraph docs give the trade-off. Hot path is immediate and visible, and it adds latency and makes the agent do two jobs. Background adds no latency and has to decide when to run.

On the lab's placeholder prices:

- **Hot path** on 25% of turns is one more call to the main model each time, re-sending the whole prompt. About $10,300 a month with the good layout. With memory placed first it is about $22,400, because the re-sent prompt is mostly uncached.
- **Background** is one extraction per session on a small model through a batch API. About $1,700 a month.

That is roughly 6x, and the hot path also adds a model call to a quarter of turns.

The split I would build:

- **Explicit requests go hot.** "Remember that I prefer Hindi summaries" gets a tool call and a confirmation. The user expects to see it happen.
- **Everything else goes to a queue** when the session goes idle. Debounce it, so a session that resumes is not extracted twice.

What breaks in the background path, and the control for each:

- **Lost work.** The queue is durable, and the write is an upsert keyed by user, session and turn, so a retry does not duplicate.
- **Lag.** A second session opened a minute later does not see the memory. State that in the design. It is the price.
- **Poisoning.** The extractor reads the transcript, so a pasted web page can ask to be remembered. The Day 43 poisoning controls belong at this point: only user-authored turns are eligible, and instructions are never stored as facts.

### Q7. The gateway fails over from the primary provider to a secondary at peak. What happens to the prompt cache and to memory, and what does that do to your quotas? (Day 23 · fallback)

The cache is gone and the memory is fine, provided I own the memory.

**Cache.** Prompt caches belong to one provider, one model and one organisation. The secondary has never seen these prefixes. Every conversation's first request there is a full-price write: 1.25x on the input instead of about 0.2x blended. Input cost per request is around six times normal until the prefixes are written, and TTFT rises too. This happens at the moment capacity is already short.

**Quotas.** Day 42's rule was that quotas are counted in tokens. If budgets were sized on cached prices, a failover burns them several times faster. Tenants then hit their limits during an incident they did not cause. So:

- Size the fallback budget on uncached prices.
- Charge actual usage, and report cached and uncached tokens separately per tenant.
- Decide in advance whether a provider failover suspends tenant budget enforcement, and write it down.

**Access.** Since LiteLLM 1.108 a fallback to a model the caller may not use is skipped by default. That is the right default, and it means a tenant restricted to one provider for residency has no fallback at all. Their availability target is that provider's, and the NFR table should say so.

**Memory.** It lives in my store, in Postgres, keyed by tenant and user. The same rendered block goes to either provider. If I had used a provider's hosted threads or memory feature, the failover would produce an assistant that has forgotten everyone. That portability is the reason to keep memory behind my own interface.

One more check: the secondary model may tokenise and behave differently, so the eval set runs against it before it is allowed as a fallback target.

### Q8. How do you prove the memory feature works before rollout? "It remembered my name" is not an eval. (Day 19 · evaluation)

I test five abilities separately, because they fail separately. They are LongMemEval's categories:

- **Extraction.** A fact stated once, many turns ago, is recalled.
- **Multi-session reasoning.** The answer needs facts from two different sessions.
- **Temporal reasoning.** "What did I ask for before the migration?"
- **Knowledge updates.** The user moved from Bengaluru to Pune. The answer is Pune.
- **Abstention.** The user never said it. The assistant says it does not know.

The benchmark is worth citing for scale: 500 questions, and a reported 30% accuracy drop for commercial assistants and long-context models. Its project page also finds that storing memory per round works better than per session.

I would not run the public benchmark as my gate. I would write 50 to 100 scripted multi-session cases from our own domain, with these measures:

- Recall of the right memory in the top k, measured apart from answer accuracy, so I know whether retrieval or reading failed.
- Stale-answer rate on the update cases.
- Abstention rate on the never-said cases.
- **Cross-user leakage, which must be zero.** It is a hard gate, not a score.

And two operational measures in the same run: cached share of input tokens and TTFT. A memory change that improves recall can halve the cache hit rate, as today's lab shows, and nobody sees it unless it sits in the same report.

It goes in the Day 26 pipeline. A change to the extraction prompt, the memory block template or the store schema runs this set before merge.

## Design scenario

### Add personal memory to the 50k-employee knowledge assistant

**Brief.** The Day 30 assistant answers 8.8M requests a month. HR and IT want it to remember each employee's role, location, preferred language and open cases across sessions. Chat goes to a managed API. A self-hosted Granite pool on vLLM, 4 to 8 replicas, serves the residency-restricted business units. The platform has a response cache with a 35% hit rate today. Finance wants the monthly cost to rise by less than 10%.

**Produce in 30 minutes:**

1. The prompt layout, block by block, with what is shared by everyone, by a tenant, by a user and by nobody.
2. The memory write path: what triggers a write, where it runs, what it costs.
3. The routing policy for the self-hosted pool, including what happens at scale-out.
4. The response cache key, and the rule that decides an entry's scope.
5. Three NFR lines with numbers: cached share, TTFT p95 in steady state and after a scale event, cross-user leakage.
6. The deletion path for one employee's memories, end to end.

**A strong answer includes:**

- Static prompt first, a memory snapshot frozen per session, new memories at the tail. It states the deletion exception.
- Background extraction on a small model, with explicit "remember this" in the hot path. A durable queue and an idempotent upsert.
- Prefix plus load routing, readiness warm-up and a per-tenant `cache_salt`.
- A scoped response cache where the write decides the scope and the default is private. An expectation that the 35% hit rate falls, with an estimate.
- A cost line showing the memory block adds about 512 input tokens a request, mostly as cache reads, plus the extraction job. It then checks that against the 10% limit.
- Deletion that covers the store, the rendered snapshot in any live session, the response cache entries in that user's scope, and the traces. Provider prompt caches expire on their own TTL, and the answer says so.
- One thing it does not solve, for example two sessions open at once.

## Lab (60 to 75 min): move the memory block, then route for the cache

Two files, standard library only. No model, no key, no GPU, no Docker, no WSL2, no `pip install`. `memory_cache_drill.py` simulates a prefix cache at block level, a pool of replicas and a response cache. `memory_cost_model.py` prices the result for 50,000 employees.

### Setup (PowerShell)

```powershell
mkdir day52; cd day52
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
# save the two files below into this folder, then:
python memory_cache_drill.py
python memory_cost_model.py
```

If activation is blocked, run `Set-ExecutionPolicy -Scope Process RemoteSigned` in that window first. The venv is optional today, since nothing is installed.

### Parts A to C · memory_cache_drill.py (45 min)

Read `block_hashes` and `build_prompt` first. The first is the whole idea of a prefix cache in eight lines. The second is the four layouts.

```python
"""Day 52 lab, Parts A-C: where agent memory sits in the prompt decides what the
gateway and the model server can cache.

Standard library only. Runs offline in a few seconds on any laptop.

    python memory_cache_drill.py

Part A  managed API   : four prompt layouts against a provider-style prefix cache
Part B  self-hosted   : four routing policies across replicas that each hold
                        their own KV (prefix) cache, with a scale-out half way
Part C  response cache: three cache-key designs, counting answers served to the
                        wrong user

Everything is a model. The token sizes, gaps and latencies in ASSUMPTIONS are
there to be changed.
"""
from __future__ import annotations

import hashlib
import random
from collections import OrderedDict, deque
from dataclasses import dataclass, field

# ---- ASSUMPTIONS -----------------------------------------------------------
SEED = 52
BLOCK = 64                 # tokens per cache block (every segment is a multiple)
STATIC_TOKENS = 3072       # tool definitions + system prompt, same for everyone
MEMORY_TOKENS = 512        # per-user memory block injected into the prompt
USER_TURN_TOKENS = 64
ASSISTANT_TURN_TOKENS = 192
MEMORY_DELTA_TOKENS = 64   # a new memory appended at the tail (frozen layout)
USERS = 300
TURNS = 8
MEMORY_WRITE_TURNS = (3, 6)    # hot-path memory writes happen before these turns
SESSION_WINDOW_S = 3600        # sessions start somewhere inside one hour
LONG_GAP_SHARE = 0.10          # share of turns that follow a 6-15 minute pause

# managed API (Part A). Multipliers are the published Anthropic ones for the
# 5-minute cache: write 1.25x, read 0.1x of the base input price.
TTL_S = 300
MIN_CACHEABLE_TOKENS = 1024
WRITE_MULT = 1.25
READ_MULT = 0.10

# self-hosted (Part B)
REPLICAS_BEFORE = 4
REPLICAS_AFTER = 5
REPLICA_CACHE_BLOCKS = 4000    # KV blocks one replica can keep (LRU beyond that)
TTFT_BASE_MS = 40              # queue + first decode step
PREFILL_MS_PER_TOKEN = 0.25    # uncached prompt tokens cost this much each
LOAD_WINDOW_S = 60             # load = requests a replica took in this window
LOAD_GUARD = 1.5               # skip a warm replica this far above the mean load
# ----------------------------------------------------------------------------

Segment = tuple[str, int]      # (content key, tokens)


def block_hashes(prompt: list[Segment]) -> list[str]:
    """Chain-hash the prompt in BLOCK-token blocks, the way a prefix cache does.

    A block's hash covers everything before it, so one changed token early in
    the prompt changes every hash after it.
    """
    out: list[str] = []
    parent = ""
    for key, tokens in prompt:
        assert tokens % BLOCK == 0, f"{key}: {tokens} is not a multiple of {BLOCK}"
        for i in range(tokens // BLOCK):
            parent = hashlib.sha1(f"{parent}|{key}|{i}".encode()).hexdigest()
            out.append(parent)
    return out


@dataclass
class PrefixCache:
    """Block cache with an optional TTL and an optional LRU capacity."""

    ttl_s: float | None = None
    capacity: int | None = None
    blocks: OrderedDict[str, float] = field(default_factory=OrderedDict)

    def lookup(self, hashes: list[str], now: float, touch: bool = True) -> int:
        """Return how many leading blocks are cached. Stops at the first miss."""
        hit = 0
        for h in hashes:
            seen = self.blocks.get(h)
            if seen is None or (self.ttl_s is not None and now - seen > self.ttl_s):
                break
            hit += 1
            if touch:
                self.blocks[h] = now
                self.blocks.move_to_end(h)
        return hit

    def store(self, hashes: list[str], now: float) -> None:
        for h in hashes:
            self.blocks[h] = now
            self.blocks.move_to_end(h)
        if self.capacity is not None:
            while len(self.blocks) > self.capacity:
                self.blocks.popitem(last=False)


@dataclass
class Request:
    at: float
    user: int
    turn: int                  # 1-based
    memory_version: int        # version of the user's memory when this turn runs
    request_id: int = 0


def workload() -> list[Request]:
    """Every user has one session of TURNS turns. Deterministic for a given SEED."""
    rng = random.Random(SEED)
    reqs: list[Request] = []
    for user in range(USERS):
        at = rng.uniform(0, SESSION_WINDOW_S)
        version = 0
        for turn in range(1, TURNS + 1):
            if turn in MEMORY_WRITE_TURNS:
                version += 1
            reqs.append(Request(at, user, turn, version))
            long_gap = rng.random() < LONG_GAP_SHARE
            at += rng.uniform(360, 900) if long_gap else rng.uniform(20, 90)
    reqs.sort(key=lambda r: r.at)
    for i, r in enumerate(reqs):
        r.request_id = i
    return reqs


def history(user: int, turn: int, with_deltas: bool) -> list[Segment]:
    """Earlier turns plus the current user message."""
    segs: list[Segment] = []
    for t in range(1, turn + 1):
        if with_deltas and t in MEMORY_WRITE_TURNS:
            segs.append((f"memdelta:{user}:{t}", MEMORY_DELTA_TOKENS))
        segs.append((f"user:{user}:{t}", USER_TURN_TOKENS))
        if t < turn:
            segs.append((f"assistant:{user}:{t}", ASSISTANT_TURN_TOKENS))
    return segs


STATIC: Segment = ("static:v1", STATIC_TOKENS)


def build_prompt(layout: str, r: Request) -> list[Segment]:
    memory: Segment = (f"mem:{r.user}:v{r.memory_version}", MEMORY_TOKENS)
    if layout == "timestamp_first":
        # "Today is 30 Nov 2026 09:14:07" at the top of the system prompt.
        return [(f"clock:{r.request_id}", BLOCK), memory, STATIC, *history(r.user, r.turn, False)]
    if layout == "memory_first":
        return [memory, STATIC, *history(r.user, r.turn, False)]
    if layout == "static_first":
        return [STATIC, memory, *history(r.user, r.turn, False)]
    if layout == "static_first_frozen":
        # Memory is a snapshot taken when the session starts. A memory written
        # during the session is appended at the tail and never edits the prefix.
        frozen: Segment = (f"mem:{r.user}:v0", MEMORY_TOKENS)
        return [STATIC, frozen, *history(r.user, r.turn, True)]
    raise ValueError(layout)


LAYOUTS = ("timestamp_first", "memory_first", "static_first", "static_first_frozen")


def tokens_of(prompt: list[Segment]) -> int:
    return sum(t for _, t in prompt)


def run_managed(layout: str) -> dict[str, float]:
    """Part A. One provider-side cache, 5-minute TTL refreshed on every hit."""
    cache = PrefixCache(ttl_s=TTL_S)
    total = read = written = 0
    for r in workload():
        prompt = build_prompt(layout, r)
        hashes = block_hashes(prompt)
        n = tokens_of(prompt)
        total += n
        if n < MIN_CACHEABLE_TOKENS:
            continue
        hit_blocks = cache.lookup(hashes, r.at)
        cache.store(hashes, r.at)
        read += hit_blocks * BLOCK
        written += n - hit_blocks * BLOCK
    plain = total - read - written
    cost_index = (read * READ_MULT + written * WRITE_MULT + plain) / total
    return {
        "input_tokens": total,
        "cached_share": read / total,
        "cost_index": cost_index,      # 1.00 = same prompt with no caching at all
    }


def pick_replica(policy: str, r: Request, hashes: list[str], caches: list[PrefixCache],
                 recent: list[deque[float]], rr: list[int]) -> int:
    n = len(caches)
    if policy == "round_robin":
        rr[0] += 1
        return rr[0] % n
    if policy == "sticky_mod":
        return r.user % n              # most users move when n changes
    load = [len(q) for q in recent]    # requests in the last LOAD_WINDOW_S seconds
    hits = [c.lookup(hashes, r.at, touch=False) for c in caches]
    if policy == "prefix_only":
        # Longest cached prefix wins, first replica wins a tie.
        return max(range(n), key=lambda i: (hits[i], -i))
    if policy == "prefix_and_load":
        best = max(hits)
        if best <= STATIC_TOKENS // BLOCK:
            # Nothing user-specific is cached anywhere, so only the shared
            # prefix is at stake. Send it to the quietest replica.
            return min(range(n), key=lambda i: (load[i], i))
        mean = sum(load) / n
        warm = [i for i in range(n) if hits[i] == best and load[i] <= LOAD_GUARD * mean + 2]
        if warm:
            return min(warm, key=lambda i: load[i])
        return min(range(n), key=lambda i: (load[i], i))   # warm but overloaded
    raise ValueError(policy)


POLICIES = ("round_robin", "sticky_mod", "prefix_only", "prefix_and_load")


def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(p * len(ordered)))]


def run_self_hosted(policy: str, layout: str = "static_first_frozen") -> dict[str, float]:
    """Part B. Each replica has its own LRU prefix cache and no TTL.

    Half way through the run a replica is added, as an autoscaler would do.
    """
    reqs = workload()
    scale_at = reqs[len(reqs) // 2].at
    started_before = {r.user for r in reqs if r.turn == 1 and r.at < scale_at}
    caches = [PrefixCache(capacity=REPLICA_CACHE_BLOCKS) for _ in range(REPLICAS_BEFORE)]
    recent: list[deque[float]] = [deque() for _ in range(REPLICAS_BEFORE)]
    served = [0] * REPLICAS_BEFORE
    rr = [0]
    scaled = False
    total = cached = 0
    carry_total = carry_cached = 0     # sessions already running when the replica arrives
    after_total = after_new = 0
    ttft: list[float] = []
    for r in reqs:
        if not scaled and r.at >= scale_at:
            scaled = True
            for _ in range(REPLICAS_AFTER - REPLICAS_BEFORE):
                caches.append(PrefixCache(capacity=REPLICA_CACHE_BLOCKS))
                recent.append(deque())
                served.append(0)
        for q in recent:
            while q and r.at - q[0] > LOAD_WINDOW_S:
                q.popleft()
        prompt = build_prompt(layout, r)
        hashes = block_hashes(prompt)
        n = tokens_of(prompt)
        i = pick_replica(policy, r, hashes, caches, recent, rr)
        hit_tokens = caches[i].lookup(hashes, r.at) * BLOCK
        caches[i].store(hashes, r.at)
        recent[i].append(r.at)
        served[i] += 1
        total += n
        cached += hit_tokens
        ttft.append(TTFT_BASE_MS + (n - hit_tokens) * PREFILL_MS_PER_TOKEN)
        if scaled:
            after_total += 1
            after_new += i >= REPLICAS_BEFORE
            if r.user in started_before and r.turn > 1 and r.at < scale_at + 300:
                carry_total += n
                carry_cached += hit_tokens
    return {
        "cached_share": cached / total,
        "ttft_mean_ms": sum(ttft) / len(ttft),
        "ttft_p95_ms": percentile(ttft, 0.95),
        "carry_cached_share": carry_cached / max(1, carry_total),
        "new_replica_share": after_new / max(1, after_total),
        "busiest_replica_share": max(served) / sum(served),
    }


# ---- Part C: the response cache --------------------------------------------
QUESTIONS = [(f"policy question {i}", False) for i in range(14)] + [
    ("what is my leave balance", True),
    ("which office am I assigned to", True),
    ("summarise my open tickets", True),
    ("what did we decide last time", True),
    ("who is my manager", True),
    ("draft the reply in my usual tone", True),
]


def answer(question: str, personal: bool, user: int) -> tuple[str, bool]:
    """Stand-in for the agent. Returns (text, used_memory)."""
    if personal:
        return f"{question} -> for user {user}", True
    return f"{question} -> same for everyone", False


def run_response_cache(key_design: str) -> dict[str, float]:
    rng = random.Random(SEED)
    cache: dict[tuple, str] = {}
    hits = wrong_user = total = 0
    for _ in range(USERS * 6):
        user = rng.randrange(USERS)
        question, personal = rng.choice(QUESTIONS)
        total += 1
        expected, _ = answer(question, personal, user)
        if key_design == "question_only":
            keys = [(question,)]
        elif key_design == "question_and_user":
            keys = [(question, user)]
        elif key_design == "scoped":
            # Look in the shared scope first, then in this user's scope.
            keys = [(question, "public"), (question, user)]
        else:
            raise ValueError(key_design)
        found = next((cache[k] for k in keys if k in cache), None)
        if found is not None:
            hits += 1
            if found != expected:
                wrong_user += 1
            continue
        text, used_memory = answer(question, personal, user)
        if key_design == "scoped":
            # The write decides the scope: anything that read memory is private.
            cache[(question, user) if used_memory else (question, "public")] = text
        else:
            cache[keys[0]] = text
    return {"hit_rate": hits / total, "wrong_user_answers": wrong_user, "requests": total}


def main() -> None:
    reqs = workload()
    print(f"Workload: {USERS} users x {TURNS} turns = {len(reqs)} requests, seed {SEED}")
    print(f"Prompt: static {STATIC_TOKENS} + memory {MEMORY_TOKENS} + history, block {BLOCK} tokens\n")

    print("Part A · managed API, one prefix cache, TTL 300 s, write 1.25x, read 0.1x")
    print(f"{'layout':<22}{'input tokens':>14}{'cached':>9}{'cost index':>12}")
    for layout in LAYOUTS:
        s = run_managed(layout)
        print(f"{layout:<22}{s['input_tokens']:>14,}{s['cached_share']:>9.1%}{s['cost_index']:>12.2f}")
    print("cost index 1.00 = the same prompts with caching off\n")

    print(f"Part B · self-hosted, {REPLICAS_BEFORE} replicas, one added half way, layout static_first_frozen")
    print(f"{'policy':<17}{'cached':>8}{'TTFT mean':>11}{'TTFT p95':>10}{'running sessions*':>19}{'new replica':>13}{'busiest':>9}")
    for policy in POLICIES:
        s = run_self_hosted(policy)
        print(f"{policy:<17}{s['cached_share']:>8.1%}{s['ttft_mean_ms']:>8.0f} ms{s['ttft_p95_ms']:>7.0f} ms"
              f"{s['carry_cached_share']:>19.1%}{s['new_replica_share']:>13.1%}{s['busiest_replica_share']:>9.1%}")
    print("* cached share for sessions already running, in the 5 minutes after the replica is added")
    print("  new replica = its share of requests after it joins (an even share would be 20%)\n")

    print("Part C · response cache, 20 questions of which 6 are personal")
    print(f"{'cache key':<20}{'hit rate':>9}{'wrong-user answers':>20}")
    for design in ("question_only", "question_and_user", "scoped"):
        s = run_response_cache(design)
        print(f"{design:<20}{s['hit_rate']:>9.1%}{s['wrong_user_answers']:>20}")


if __name__ == "__main__":
    main()
```

### Expected output

```text
Workload: 300 users x 8 turns = 2400 requests, seed 52
Prompt: static 3072 + memory 512 + history, block 64 tokens

Part A · managed API, one prefix cache, TTL 300 s, write 1.25x, read 0.1x
layout                  input tokens   cached  cost index
timestamp_first           11,059,200     0.0%        1.25
memory_first              10,905,600    55.2%        0.62
static_first              10,905,600    84.9%        0.27
static_first_frozen       11,078,400    90.6%        0.21
cost index 1.00 = the same prompts with caching off

Part B · self-hosted, 4 replicas, one added half way, layout static_first_frozen
policy             cached  TTFT mean  TTFT p95  running sessions*  new replica  busiest
round_robin         79.9%     272 ms    600 ms              75.6%        20.0%    22.5%
sticky_mod          92.4%     128 ms    184 ms              85.5%        17.9%    23.7%
prefix_only         92.9%     122 ms    184 ms              94.4%         0.0%   100.0%
prefix_and_load     93.0%     121 ms    184 ms              94.4%        17.3%    24.4%
* cached share for sessions already running, in the 5 minutes after the replica is added
  new replica = its share of requests after it joins (an even share would be 20%)

Part C · response cache, 20 questions of which 6 are personal
cache key            hit rate  wrong-user answers
question_only           98.9%                 519
question_and_user       12.1%                   0
scoped                  73.1%                   0
```

The run is seeded, so your numbers should match these exactly.

### Part D · memory_cost_model.py (20 min)

```python
"""Day 52 lab, Part D: what memory costs through the gateway each month.

Standard library only. Keep it in the same folder as memory_cache_drill.py,
because the cached shares come from that simulation.

    python memory_cost_model.py

Two questions:
  1. What does each prompt layout cost for 50,000 employees?
  2. Is it cheaper to write memories in the hot path or in the background?

Every price below is a placeholder. Put your contract prices in before you
quote a number to anyone.
"""
from __future__ import annotations

from memory_cache_drill import LAYOUTS, READ_MULT, TURNS, USERS, WRITE_MULT, run_managed

# ---- ASSUMPTIONS -----------------------------------------------------------
EMPLOYEES = 50_000
QUERIES_PER_DAY = 8
WORKING_DAYS = 22
OUTPUT_TOKENS = 300                # answer tokens per request

# placeholder prices, USD per million tokens
MAIN_INPUT = 3.00
MAIN_OUTPUT = 15.00
SMALL_INPUT = 0.50                 # small model used for background extraction
SMALL_OUTPUT = 2.50
BATCH_MULT = 0.50                  # assumed batch discount, check your provider

# memory writes
HOT_PATH_WRITE_SHARE = 0.25        # share of requests where the agent calls save_memory
HOT_PATH_TOOL_OUTPUT = 120         # tokens of tool-call JSON the main model emits
EXTRACTION_INSTRUCTIONS = 448      # background extractor prompt
EXTRACTION_OUTPUT = 200            # memories extracted per session, as JSON
# ----------------------------------------------------------------------------

REQUESTS = EMPLOYEES * QUERIES_PER_DAY * WORKING_DAYS
SESSIONS = REQUESTS // TURNS
REQUESTS_IN_DRILL = USERS * TURNS


def usd(tokens: float, price_per_million: float) -> float:
    return tokens / 1_000_000 * price_per_million


def layout_costs() -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for layout in LAYOUTS:
        s = run_managed(layout)
        avg_input = s["input_tokens"] / REQUESTS_IN_DRILL
        input_cost = usd(avg_input * REQUESTS, MAIN_INPUT) * s["cost_index"]
        output_cost = usd(OUTPUT_TOKENS * REQUESTS, MAIN_OUTPUT)
        out[layout] = {
            "avg_input": avg_input,
            "cached_share": s["cached_share"],
            "input_cost": input_cost,
            "total": input_cost + output_cost,
        }
    return out


def hot_path_write_cost(avg_input: float, cached_share: float) -> float:
    """The agent decides to save a memory, so the turn needs one more model call.

    The extra call re-sends the whole prompt. With a good layout most of it is
    a cache read; the rest is written to the cache again.
    """
    calls = REQUESTS * HOT_PATH_WRITE_SHARE
    blended = cached_share * READ_MULT + (1 - cached_share) * WRITE_MULT
    return usd(calls * avg_input, MAIN_INPUT) * blended + usd(calls * HOT_PATH_TOOL_OUTPUT, MAIN_OUTPUT)


def background_write_cost(avg_input: float) -> float:
    """One extraction per session on a small model through the batch API."""
    transcript = avg_input            # roughly the last prompt of the session
    cost_in = usd(SESSIONS * (transcript + EXTRACTION_INSTRUCTIONS), SMALL_INPUT)
    cost_out = usd(SESSIONS * EXTRACTION_OUTPUT, SMALL_OUTPUT)
    return (cost_in + cost_out) * BATCH_MULT


def main() -> None:
    print(f"{EMPLOYEES:,} employees x {QUERIES_PER_DAY} queries x {WORKING_DAYS} days = {REQUESTS:,} requests a month")
    print(f"{SESSIONS:,} sessions a month at {TURNS} turns a session")
    print(f"Placeholder prices: main ${MAIN_INPUT:.2f} in / ${MAIN_OUTPUT:.2f} out, "
          f"small ${SMALL_INPUT:.2f} in / ${SMALL_OUTPUT:.2f} out, per million tokens\n")

    costs = layout_costs()
    print("1. Prompt layout")
    print(f"{'layout':<22}{'avg input':>10}{'cached':>9}{'input $/month':>16}{'total $/month':>16}")
    for layout, c in costs.items():
        print(f"{layout:<22}{c['avg_input']:>10,.0f}{c['cached_share']:>9.1%}{c['input_cost']:>16,.0f}{c['total']:>16,.0f}")
    worst = costs["timestamp_first"]["total"]
    best = costs["static_first_frozen"]["total"]
    print(f"Moving the clock and the memory block saves ${worst - best:,.0f} a month, "
          f"{(worst - best) / worst:.0%} of the bill.\n")

    c = costs["static_first_frozen"]
    hot = hot_path_write_cost(c["avg_input"], c["cached_share"])
    hot_bad = hot_path_write_cost(costs["memory_first"]["avg_input"], costs["memory_first"]["cached_share"])
    bg = background_write_cost(c["avg_input"])
    print("2. Memory writes")
    print(f"{'strategy':<44}{'$/month':>12}")
    print(f"{'hot path, static_first_frozen layout':<44}{hot:>12,.0f}")
    print(f"{'hot path, memory_first layout':<44}{hot_bad:>12,.0f}")
    print(f"{'background, small model, batch':<44}{bg:>12,.0f}")
    print(f"Hot path costs {hot / bg:.1f}x the background job and adds one model call "
          f"to {HOT_PATH_WRITE_SHARE:.0%} of turns.")




if __name__ == "__main__":
    main()
```

### Expected output

```text
50,000 employees x 8 queries x 22 days = 8,800,000 requests a month
1,100,000 sessions a month at 8 turns a session
Placeholder prices: main $3.00 in / $15.00 out, small $0.50 in / $2.50 out, per million tokens

1. Prompt layout
layout                 avg input   cached   input $/month   total $/month
timestamp_first            4,608     0.0%         152,064         191,664
memory_first               4,544    55.2%          73,846         113,446
static_first               4,544    84.9%          32,886          72,486
static_first_frozen        4,616    90.6%          25,350          64,950
Moving the clock and the memory block saves $126,714 a month, 66% of the bill.

2. Memory writes
strategy                                         $/month
hot path, static_first_frozen layout              10,297
hot path, memory_first layout                     22,421
background, small model, batch                     1,668
Hot path costs 6.2x the background job and adds one model call to 25% of turns.
```

The prices are placeholders. The model leaves out retrieved documents, which sit at the tail and are never cached, so the real saving as a share of the bill is smaller than 66%. The background figure is an upper bound, because it sends the static prompt to the extractor as well.

### Questions to answer in your notes

1. `timestamp_first` has a cost index of 1.25, worse than no caching. Which two constants produce that number?
2. Set `MEMORY_WRITE_TURNS = ()`. `static_first` and `static_first_frozen` now cache the same share. Why?
3. Set `LONG_GAP_SHARE = 0.5`. Which layout loses most, and what does that say about choosing the 1 hour TTL?
4. In Part B, `prefix_only` has the best cached share and is the worst design. Which column shows it, and what does the model leave out that would show it in TTFT?
5. In Part C, change `answer` so one "policy" question quietly reads memory. Does the scoped design still have zero wrong-user answers? What does that tell you about who sets `used_memory`?

### Stretch goals

1. **Consistent hashing.** Add a `sticky_ring` policy that places each replica at 100 points on a hash ring and sends a user to the next point clockwise. Show that the running-sessions column recovers to near the prefix-aware figure after scale-out.
2. **See it on a real model.** With Ollama running and any small model you already have (`ollama list`), send the same 2,000-token system prompt twice through `/api/chat`, then send it again with one changed word at the top. Compare `prompt_eval_duration` across the three responses. I did not run this one: this environment has no Ollama.

## Decision to defend

### ADR-052: Memory placement and cache-aware routing for the knowledge assistant

Title
:   Memory placement and cache-aware routing for the knowledge assistant

Status
:   Proposed · 2026-11-30

Context
:   The assistant serves 50k employees, 8.8M requests a month, and is gaining per-user memory. Prompts carry about 3,000 shared tokens of tools and instructions and about 500 tokens of memory. Managed traffic depends on provider prompt caching. Restricted units are served by 4 to 8 vLLM replicas. In the lab model, layout alone moves the cached share of input from 0% to 91% and the monthly bill by about two thirds.

Options
:   (A) Live memory block near the top of the system prompt, round-robin routing, memories written in the hot path. (B) Static prompt first, memory frozen per session with new memories at the tail, background extraction with explicit saves in the hot path, prefix plus load routing, response cache scoped at write time. (C) No memory block: the agent fetches memories through a tool when it needs them.

Decision
:   B. The prompt template is ordered shared, tenant, user, conversation, and that order is tested in CI by asserting the cached share on a replayed session. Deletions and consent changes re-render the block at once. Memory stays in our Postgres store behind a `MemoryStore` interface and never in a provider's hosted memory. C is kept for facts an agent acts on, which are read at the moment of use.

Consequences
:   + About 91% of input tokens are cache reads in the lab model, and a memory write costs no cached prefix. Failover to another provider keeps memory intact. One routing policy serves steady state and scale-out. − The memory block is up to one session stale. The background path adds a queue, a small model and a lag before other sessions see a memory. Prefix-aware routing needs cache state from every replica and is one more component to run. The response cache hit rate falls, because personal answers are no longer shared. Not solved: whether extracted memories are correct. That needs the five-ability eval set.

## Read if you have 30 more minutes

- [Anthropic prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching). Read the prefix order, the breakpoint rules and the pricing table. It is the source for Q1 and for the lab's multipliers.
- [Intelligent inference scheduling with llm-d](https://developers.redhat.com/articles/2026/06/11/intelligent-inference-scheduling-llm-d-red-hat-ai). The filter, score, pick pipeline and the default scorer profile. It is the source for Q3, and the benchmark setup is stated clearly enough to criticise.
- [LangGraph memory overview](https://docs.langchain.com/oss/python/concepts/memory). Hot path against background, profile against collection. It is the source for Q6.
- [LongMemEval](https://arxiv.org/abs/2410.10813v2). Read the abstract and the five question types, then the findings on the [project page](https://xiaowu0162.github.io/long-mem-eval/).

### Repos to skim

- [vllm-project/vllm](https://github.com/vllm-project/vllm). Read the [prefix caching design page](https://docs.vllm.ai/design/prefix_caching.html) beside the code it describes, and find where `cache_salt` enters the first block's hash. Last commit 29 Nov 2026. PyPI 0.34.0.
- [llm-d/llm-d-inference-scheduler](https://github.com/llm-d/llm-d-inference-scheduler). Look at the scorer plugins and how their weights are configured. This is today's Part B in production form. Last commit 29 Nov 2026.
- [langchain-ai/langgraph](https://github.com/langchain-ai/langgraph). Read `BaseStore` and the Postgres store for namespaces, `put` and `search`. Last commit 25 Nov 2026. PyPI 1.2.24.
- [getzep/graphiti](https://github.com/getzep/graphiti). A temporal knowledge graph for agent memory. Look at how a fact is given a validity period, which is the knowledge-update case in Q8. Last commit 27 Nov 2026. PyPI `graphiti-core` 0.32.1.

The benchmark code is at [xiaowu0162/LongMemEval](https://github.com/xiaowu0162/LongMemEval). Its last commit was 11 May 2026, so treat it as a fixed benchmark and not a maintained library.

## Tomorrow

**Day 53:** revision drill on Day 25 (Kubernetes for GenAI) and Day 26 (CI/CD for GenAI).

## Sources

- https://platform.claude.com/docs/en/build-with-claude/prompt-caching
- https://developers.openai.com/api/docs/guides/prompt-caching
- https://developers.openai.com/cookbook/examples/prompt_caching_201
- https://docs.vllm.ai/design/prefix_caching.html
- https://developers.redhat.com/articles/2026/06/11/intelligent-inference-scheduling-llm-d-red-hat-ai
- https://developers.redhat.com/articles/2025/10/07/master-kv-cache-aware-routing-llm-d-efficient-ai-inference
- https://docs.litellm.ai/release_notes/v1.108.0/v1-108-0
- https://docs.litellm.ai/release_notes/v1.109.0/v1-109-0.md
- https://ibm.github.io/watsonx-ai-python-sdk/v1.9.1/model_gateway.html
- https://docs.langchain.com/oss/python/concepts/memory
- https://docs.langchain.com/oss/python/langgraph/stores.md
- https://arxiv.org/abs/2410.10813v2
- https://xiaowu0162.github.io/long-mem-eval/
- https://pypi.org/project/vllm/
- https://pypi.org/project/litellm/
- https://pypi.org/project/langgraph/
- https://pypi.org/project/langgraph-checkpoint-postgres/
- https://pypi.org/project/langmem/
- https://pypi.org/project/mem0ai/
- https://pypi.org/project/graphiti-core/
- https://pypi.org/project/letta/

How these were checked. Versions and dates come from PyPI's JSON API today. The five repositories were reached with git today and the last-commit dates come from a shallow clone. I have no star counts. The Anthropic page was read in part: the prefix order, breakpoints, TTLs, multipliers and minimum lengths were read directly, and the invalidation table was not. The OpenAI guide and the LiteLLM release notes were read partly through summaries, so the OpenAI figures and anything in LiteLLM beyond the breaking changes are unconfirmed. The vLLM page was read in part, and I did not confirm whether prefix caching is on by default. The watsonx product page returned no article text, so the Model Gateway lines rest on the SDK docs for v1.9.1 only. Every lab number comes from running the two files on Python 3.13 in this run.

## Lab files in this folder

- [`lab/memory_cache_drill.py`](lab/memory_cache_drill.py)
- [`lab/memory_cost_model.py`](lab/memory_cost_model.py)
