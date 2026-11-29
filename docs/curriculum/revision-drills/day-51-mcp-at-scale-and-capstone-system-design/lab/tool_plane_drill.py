"""Day 51 lab, part A: a stateless MCP pool behind a round-robin.

Starts two replicas of mcp_replica.py and sends each call to the next replica
in turn, which is what a plain load balancer does. Three experiments:

  1. handles kept in process memory  -> follow-up calls fail on the other replica
  2. handles kept in a shared store  -> any replica can answer
  3. tools/list with ttlMs 0 and 60000 -> how many list requests reach the pool

Run:  python tool_plane_drill.py
"""
from __future__ import annotations

import asyncio
import itertools
import json
import socket
import subprocess
import sys
import time
from pathlib import Path

from mcp import Client

HERE = Path(__file__).parent
PORTS = {"A": 8101, "B": 8102}
N_EXPORTS = 10
N_LISTS = 50


def wait_for_port(port: int, timeout: float = 20.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket() as s:
            s.settimeout(0.3)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.2)
    raise RuntimeError(f"replica on port {port} did not start")


class Pool:
    """Two replicas plus a round-robin over one client per replica."""

    def __init__(self, store: str, ttl_ms: int = 0) -> None:
        self.store, self.ttl_ms = store, ttl_ms
        self.procs: list[subprocess.Popen] = []

    def __enter__(self) -> "Pool":
        db = HERE / "handles.db"
        db.unlink(missing_ok=True)
        for name, port in PORTS.items():
            self.procs.append(subprocess.Popen(
                [sys.executable, str(HERE / "mcp_replica.py"), "--port", str(port), "--name", name,
                 "--store", self.store, "--db", str(db), "--ttl-ms", str(self.ttl_ms)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        for port in PORTS.values():
            wait_for_port(port)
        return self

    def __exit__(self, *exc) -> None:
        for p in self.procs:
            p.terminate()
        for p in self.procs:
            p.wait(timeout=10)
        (HERE / "handles.db").unlink(missing_ok=True)


def payload(result) -> dict:
    """Tool results come back as structured content, or as JSON text."""
    data = getattr(result, "structured_content", None)
    if data is None:
        data = json.loads(result.content[0].text)
    return data.get("result", data) if isinstance(data, dict) else data


async def handle_experiment(store: str) -> None:
    with Pool(store):
        async with Client(f"http://127.0.0.1:{PORTS['A']}/mcp") as a, \
                   Client(f"http://127.0.0.1:{PORTS['B']}/mcp") as b:
            rr = itertools.cycle([a, b])               # the load balancer
            if store == "memory":
                print(f"  negotiated protocol version: {a.protocol_version}")
            ok = failed = 0
            first_error = ""
            for i in range(N_EXPORTS):
                started = payload(await next(rr).call_tool("start_export", {"dataset": f"hr-{i}"}))
                status = await next(rr).call_tool("export_status", {"handle": started["handle"]})
                if getattr(status, "is_error", False):
                    failed += 1
                    first_error = first_error or status.content[0].text
                else:
                    ok += 1
            print(f"  store={store:<7} follow-up calls ok={ok:>2}  failed={failed:>2}"
                  + (f"   first error: {first_error}" if first_error else ""))


async def list_experiment(ttl_ms: int) -> int:
    with Pool("shared", ttl_ms):
        async with Client(f"http://127.0.0.1:{PORTS['A']}/mcp") as a:
            size = 0
            for _ in range(N_LISTS):
                tools = await a.list_tools()
                size = len(json.dumps([t.model_dump(mode="json", exclude_none=True) for t in tools.tools]))
            stats = payload(await a.call_tool("replica_stats", {}))
            print(f"  ttlMs={ttl_ms:<6} client asked {N_LISTS} times, replica answered "
                  f"{stats['tools_list_calls']:>2} tools/list requests")
            return size


async def main() -> None:
    print("1 and 2. A handle minted on one replica, used on the next")
    await handle_experiment("memory")
    await handle_experiment("shared")
    print("\n3. tools/list caching")
    await list_experiment(0)
    size = await list_experiment(60_000)
    n_tools = 6
    print(f"\n  tools/list payload: {size} characters for {n_tools} tools, "
          f"about {size // 4 // n_tools} tokens a tool at 4 characters a token")
    print("  Put that per-tool figure into TOKENS_PER_TOOL in tool_plane_model.py.")


if __name__ == "__main__":
    asyncio.run(main())
