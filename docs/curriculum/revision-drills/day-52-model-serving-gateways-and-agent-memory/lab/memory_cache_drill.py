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
