"""One replica of a stateless MCP server (Streamable HTTP, spec 2026-07-28).

Day 51 lab, part A. tool_plane_drill.py starts two of these on different ports
to stand in for a pool behind a round-robin load balancer.

    python mcp_replica.py --port 8101 --name A --store memory
    python mcp_replica.py --port 8102 --name B --store shared --ttl-ms 60000
"""
from __future__ import annotations

import argparse
import sqlite3
import uuid
from pathlib import Path

from mcp.server.caching import CacheHint
from mcp.server.mcpserver import MCPServer

args = argparse.ArgumentParser()
args.add_argument("--port", type=int, required=True)
args.add_argument("--name", required=True)
args.add_argument("--store", choices=["memory", "shared"], default="memory")
args.add_argument("--db", default=str(Path(__file__).with_name("handles.db")))
args.add_argument("--ttl-ms", type=int, default=0)
cfg = args.parse_args()

LIST_CALLS = 0  # how many tools/list requests this replica answered


class CountingServer(MCPServer):
    async def list_tools(self, *a, **kw):
        global LIST_CALLS
        LIST_CALLS += 1
        return await super().list_tools(*a, **kw)


mcp = CountingServer(
    "hr-it-tools",
    log_level="ERROR",
    # ttlMs and cacheScope on tools/list. "public" means the list is the same
    # for every caller. If your list depends on the caller's role, use "private".
    cache_hints={"tools/list": CacheHint(ttl_ms=cfg.ttl_ms, scope="public")},
)

# --- where a handle lives is the whole experiment ---------------------------
_memory: dict[str, str] = {}


def _db() -> sqlite3.Connection:
    con = sqlite3.connect(cfg.db, timeout=5)
    con.execute("CREATE TABLE IF NOT EXISTS handles (id TEXT PRIMARY KEY, dataset TEXT)")
    return con


def _put(handle: str, dataset: str) -> None:
    if cfg.store == "memory":
        _memory[handle] = dataset
    else:
        with _db() as con:
            con.execute("INSERT INTO handles VALUES (?, ?)", (handle, dataset))


def _get(handle: str) -> str | None:
    if cfg.store == "memory":
        return _memory.get(handle)
    with _db() as con:
        row = con.execute("SELECT dataset FROM handles WHERE id = ?", (handle,)).fetchone()
    return row[0] if row else None


# --- tools ------------------------------------------------------------------
@mcp.tool()
async def start_export(dataset: str) -> dict:
    """Start an export of an HR or IT dataset and return a handle.

    Pass the handle to export_status to check progress. The protocol has no
    session, so the handle is the only thing that links the two calls.
    """
    handle = uuid.uuid4().hex[:12]
    _put(handle, dataset)
    return {"handle": handle, "served_by": cfg.name}


@mcp.tool()
async def export_status(handle: str) -> dict:
    """Return the status of an export started with start_export."""
    dataset = _get(handle)
    if dataset is None:
        raise ValueError(f"unknown handle {handle} on replica {cfg.name}")
    return {"handle": handle, "dataset": dataset, "status": "ready", "served_by": cfg.name}


@mcp.tool()
async def search_policies(query: str, region: str = "IN", top_k: int = 5) -> list[dict]:
    """Search HR and IT policy documents the caller is allowed to read.

    Returns title, section, effective date and a short passage for each hit.
    Use it for questions about leave, travel, expenses, device and access policy.
    """
    return [{"title": "Leave policy", "section": "4.2", "region": region, "passage": query[:40]}][:top_k]


@mcp.tool()
async def get_leave_balance(employee_id: str, leave_type: str = "earned") -> dict:
    """Return the leave balance for an employee. The caller must be the employee or their manager."""
    return {"employee_id": employee_id, "leave_type": leave_type, "days": 11.5}


@mcp.tool()
async def raise_ticket(summary: str, category: str, idempotency_key: str, urgency: str = "normal") -> dict:
    """Raise an IT service ticket. Writes to the ticketing system.

    idempotency_key must be the same on a retry of the same request, so that a
    retry returns the first ticket and does not create a second one.
    """
    return {"ticket": "INC" + idempotency_key[:6].upper(), "category": category, "urgency": urgency}


@mcp.tool()
async def replica_stats() -> dict:
    """Lab only: how many tools/list requests this replica has answered."""
    return {"replica": cfg.name, "tools_list_calls": LIST_CALLS}


if __name__ == "__main__":
    mcp.run(transport="streamable-http", host="127.0.0.1", port=cfg.port,
            json_response=True, stateless_http=True)
