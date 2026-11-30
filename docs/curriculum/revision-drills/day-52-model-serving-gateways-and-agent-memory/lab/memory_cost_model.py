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
