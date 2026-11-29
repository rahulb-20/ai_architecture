"""Day 51 lab, part B: size and price the tool plane of the 50k-employee assistant.

Pure Python, no installs. Every number in ASSUMPTIONS is yours to change. The
prices are placeholders, not vendor quotes. Put in your contract rates.

Run:  python tool_plane_model.py
"""
from __future__ import annotations

from dataclasses import dataclass

# ---- ASSUMPTIONS -----------------------------------------------------------
EMPLOYEES = 50_000
QUERIES_PER_USER_PER_DAY = 8
WORKING_DAYS = 22
ACTION_SHARE = 0.20            # share of requests routed to the agent (the rest is RAG or cache)
MODEL_TURNS_PER_ACTION = 3     # model calls in one agent request; tool definitions ride on each
TOOL_CALLS_PER_ACTION = 2.0
TOKENS_PER_TOOL = 111          # measured in part A; real enterprise tools are often 2 to 4 times this
PRICE_IN_PER_M = 0.50          # currency units per 1M input tokens (placeholder)
CACHED_READ_DISCOUNT = 0.90    # prompt-cache read discount on a stable prefix (placeholder)
CACHE_HIT_RATE = 0.80          # share of model calls that hit the cached prefix

PEAK_HOUR_SHARE = 0.18         # share of a day's traffic in the busiest hour (10:00 IST)
BURST = 2.0                    # peak second over the peak-hour average
RPS_PER_REPLICA = 40           # sustained tool calls a second per replica (measure yours)
AGENT_WORKERS = 60             # agent-runtime processes, each with its own MCP client cache
SERVERS = 40
SESSIONS_PER_USER_PER_DAY = 3  # a client with no cache lists tools once a session, per server
# ----------------------------------------------------------------------------


@dataclass
class Exposure:
    name: str
    tools_in_prompt: int
    extra_turns: float = 0.0   # tool search costs an extra model turn on some requests
    cacheable: bool = True     # is the tool block a stable prefix?


def monthly_requests() -> float:
    return EMPLOYEES * QUERIES_PER_USER_PER_DAY * WORKING_DAYS


def tool_tax(e: Exposure) -> tuple[float, float, float]:
    """Monthly input tokens spent on tool definitions, and cost without and with prompt caching."""
    turns = monthly_requests() * ACTION_SHARE * (MODEL_TURNS_PER_ACTION + e.extra_turns)
    tokens = turns * e.tools_in_prompt * TOKENS_PER_TOOL
    full = tokens / 1e6 * PRICE_IN_PER_M
    cached = full * (1 - CACHE_HIT_RATE * CACHED_READ_DISCOUNT) if e.cacheable else full
    return tokens, full, cached


def capacity() -> None:
    per_day = EMPLOYEES * QUERIES_PER_USER_PER_DAY * ACTION_SHARE * TOOL_CALLS_PER_ACTION
    peak_rps = per_day * PEAK_HOUR_SHARE / 3600 * BURST
    need = -(-peak_rps // RPS_PER_REPLICA)          # ceiling
    print(f"Tool calls a day            {per_day:>12,.0f}")
    print(f"Peak tool calls a second    {peak_rps:>12,.1f}")
    print(f"Replicas for peak           {need:>12,.0f}")
    print(f"Replicas with N+1, 2 zones  {max(need + 1, 2):>12,.0f}")
    print()
    no_cache = EMPLOYEES * SESSIONS_PER_USER_PER_DAY * SERVERS
    for ttl_s in (0, 60, 3600):
        if ttl_s == 0:
            lists = no_cache
        else:
            # each agent worker refreshes each server's list once per TTL in a 10-hour day
            lists = min(no_cache, AGENT_WORKERS * SERVERS * (10 * 3600 / ttl_s))
        print(f"tools/list a day, ttl {ttl_s:>5}s {lists:>12,.0f}")


def main() -> None:
    print(f"Requests a month            {monthly_requests():>12,.0f}")
    print(f"Agent requests a month      {monthly_requests() * ACTION_SHARE:>12,.0f}\n")
    options = [
        Exposure("A  every tool from 40 servers", SERVERS * 8),
        Exposure("B  per-role toolset", 25),
        Exposure("C  tool search, 3 meta + 5 loaded", 8, extra_turns=0.5, cacheable=False),
    ]
    print(f"{'Exposure':<36}{'tools':>6}{'tokens/turn':>13}{'tokens/month':>16}{'no cache':>11}{'cached':>10}")
    for e in options:
        tokens, full, cached = tool_tax(e)
        print(f"{e.name:<36}{e.tools_in_prompt:>6}{e.tools_in_prompt * TOKENS_PER_TOOL:>13,}"
              f"{tokens:>16,.0f}{full:>11,.0f}{cached:>10,.0f}")
    print("\nCost is in the currency of PRICE_IN_PER_M, per month, for tool definitions only.\n")
    capacity()


if __name__ == "__main__":
    main()
