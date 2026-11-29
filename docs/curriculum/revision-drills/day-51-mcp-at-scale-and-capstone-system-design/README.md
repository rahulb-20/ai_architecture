# Day 51 — Revision: MCP at Scale + Capstone System Design

> Part of the [GenAI Architect study path](../../README.md) · Revision drill · [Original interactive pack](https://claude.ai/artifact/NSoYRcnFk5y1GjxP9oZAqT)

Day 51 · Revision drill · Sun 29 Nov 2026

# MCP at scale + the capstone system design

Revisits Day 20 and Day 30. MCP was last drilled on Days 31 and 40 (the stateless core, auth, approval flows). The capstone has not been drilled since Day 30. Today joins them in one review question: the 50k-employee assistant is about to get 40 MCP servers, so what does the tool plane look like, what does it cost, and what breaks first? You get a two-minute recap, 8 hard questions with model answers, one design scenario and a 60 to 75 minute lab that runs offline on your laptop.

JD lines covered: agentic frameworks (MCP, tool calling, guardrails) · cloud architecture for GenAI (IAM, networking, managed services) · HLD/LLD, NFRs, decision logs, cost estimates · scalability, resilience · explaining complex AI simply to stakeholders.

## Two-minute recap: what is current

### MCP (Day 20)

- **Current spec revision: 2026-07-28.** Its changelog names no newer one. The core is stateless: no `initialize`, no `Mcp-Session-Id`, and every request carries the protocol version and client capabilities in `_meta`.
- **Python SDK: `mcp` 2.3.0** on PyPI (2 Oct 2026). The lab ran on it under Python 3.13 and the client negotiated 2026-07-28.
- **v1 imports are gone.** `from mcp.server.fastmcp import FastMCP` fails in v2. Use `from mcp.server.mcpserver import MCPServer`. The standalone `fastmcp` package is a different project, at 4.2.6.
- **The high-level client is `mcp.Client`.** Pass it a URL. Its default `mode="auto"` probes `server/discover` and falls back to the old handshake.
- **Stateless HTTP is a run option:** `mcp.run(transport="streamable-http", stateless_http=True, json_response=True)`.
- **Cache hints are a constructor argument:** `cache_hints={"tools/list": CacheHint(ttl_ms=60000, scope="public")}`. The default is `ttl_ms=0` and `private`.
- **Broken streams are not resumed.** `Last-Event-ID` is removed. The client sends the request again with a new id, so a write tool sees a second call. Idempotency keys again.
- **Auth changes:** clients validate the RFC 9207 `iss` value, client credentials are bound to their issuer, and Dynamic Client Registration is deprecated in favour of Client ID Metadata Documents.

### Capstone: the 50k-employee knowledge assistant (Day 30)

- **The anchor numbers:** 50,000 employees, 8 queries a day, 22 working days, so 8.8M requests a month. Say them before you draw anything.
- **Route before you retrieve.** A small model sends each query to cache, RAG, action or refusal. Only the action route pays for tools.
- **Every box needs an owner and an NFR.** Yesterday's composite-availability point applies: five dependencies at 99.9% to 99.95% give about 99.65%.
- **Actions change the risk class.** Read-only Q&A can be wrong. A write can be wrong and permanent. That is why the tool plane gets its own gateway, its own evals and its own rollout order.
- **LiteLLM today:** 1.111.1 was published on PyPI today, 29 Nov. The 1.108 line is the LTS (released 4 Nov). After October's compromised release, do not take a same-day version. Since 1.108.0, fallbacks to models the caller cannot use are skipped by default (`enforce_fallback_model_access`).

## The picture to draw: the tool plane

Draw this when someone says "and now it should take actions".

![Agent workers call an MCP gateway, which routes to a round-robin pool of stateless MCP replicas that share a handle store](diagrams/fig-1.svg)

## How to expose tools: the trade-offs

Token figures come from the lab model at 111 tokens a tool. Replace them with your own.

| Option                          | Pick it when                              | How it fails                                                                            | Cost and latency                                                                                           |
|---------------------------------|-------------------------------------------|-----------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------|
| Every tool in the prompt        | One team, under about 20 tools            | Wrong tool chosen, context crowded out, every server's descriptions reach every user    | 35,520 tokens a turn at 320 tools. Cacheable, but still the highest row                                    |
| Per-role toolset at the gateway | Roles are known and stable. The default   | Toolset drift, a role that needs a tool outside its set, someone has to own the mapping | 2,775 tokens a turn at 25 tools. Stable prefix, so it caches well                                          |
| Tool search                     | Long tail, hundreds of rarely used tools  | Search misses the right tool and the agent says it cannot help. Harder to evaluate      | 888 tokens a turn, plus an extra model turn on some requests. The tool block changes, so less of it caches |
| Direct function calling, no MCP | Tools are private to one app and one team | No reuse, every app re-implements auth and audit                                        | No extra hop. Same token cost per tool                                                                     |

## 8 hard questions

Answer each aloud in under 90 seconds before you read the model answer. Q1 to Q4 are MCP. Q5 to Q8 are the capstone.

### Q1. An export tool on your MCP server works in test and fails about half the time in production. Production has two replicas behind a round-robin. Why, and what is the design rule? (Day 20 · state)

Since the 2026-07-28 revision the protocol has no session. `initialize` and `Mcp-Session-Id` are gone, and the release post says any request can land on any instance behind a plain round-robin load balancer. The tool kept its export in a Python dict. Test had one process, so the follow-up call found it. Production has two, so the follow-up lands on the replica that never saw it.

The rule: the protocol is stateless, the application does not have to be. State that outlives one call needs a handle that the tool returns and the model passes back as an argument, and the handle must resolve in a store every replica can reach.

- **Store.** Redis or Postgres with an expiry. Sticky routing only hides the bug until a replica restarts.
- **Binding.** The model carries the handle, so treat it as attacker-controlled. Look it up together with the caller's identity. A handle that works for any caller is an IDOR.
- **Shape.** Random and opaque, or signed if it carries data. Never a row id.

The lab shows it: 10 of 10 follow-ups fail with the dict when calls alternate, 10 of 10 pass with a shared store.

### Q2. List results now carry ttlMs and cacheScope. What do they buy you at 50k users, and how does a wrong value become a security incident? (Day 20 · caching)

They let a client reuse `tools/list` without asking again. In the lab a client that asked 50 times sent 1 request with `ttlMs` 60000 and 50 with 0. In the capacity model, 50k users with three sessions a day across 40 servers is 6 million list requests a day with no cache and 24,000 with a one-hour TTL held by 60 agent workers.

The two values are also a security setting.

- **`cacheScope`.** `public` says the result is the same for every caller. If your list is filtered by role and you mark it public, a shared cache can hand a manager's tools to an intern. The Python SDK keeps private entries apart by a partition, and its docstring says to derive that partition from a verified credential and never from request data.
- **`ttlMs`.** It is your revocation delay for discovery. Remove a tool and clients may still offer it for up to the TTL. The SDK clamps it at 24 hours.

So the list cache is never the control. Authorisation is checked again on every `tools/call`. I would set minutes for role-filtered lists and an hour for public ones, and state both in the LLD.

### Q3. You have 40 internal MCP servers. Do agents connect to each one, or do you put an MCP gateway in front? What can the gateway do that a server cannot, and what new risk does it add? (Day 20 · gateway)

At 40 servers I put a gateway in front. Three jobs belong in one place.

- **Identity.** It verifies the user's token once and exchanges it for a token scoped to the one server being called. Servers never receive a token that was issued for something else.
- **Exposure.** It decides which tools a role can see, so the prompt carries 25 tools and not 320.
- **Evidence.** One audit record, one rate limit and one kill switch per tool.

The 2026-07-28 revision makes this cheaper. Streamable HTTP requests must carry `Mcp-Method` and `Mcp-Name` headers, and the release post says gateways can route and authorize on headers directly.

The new risks:

- **Header and body can disagree.** If the gateway authorises `Mcp-Name: search_policies` and the body calls `raise_ticket`, that is a bypass. The spec defines a `HeaderMismatch` error (-32020). I would test that my server SDK rejects a mismatch and not assume it.
- **Confused deputy.** If the gateway calls servers with its own broad credential, every user gets the gateway's rights. Hence the token exchange.
- **One more thing that can be down.** It needs the same N+1 and the same supply-chain controls as the model gateway.

Products to name: IBM ContextForge, and the MCP gateway inside LiteLLM. I have not benchmarked either.

### Q4. Half your servers still run the v1 Python SDK with sessions. Clients are moving to 2026-07-28. Give me the migration plan. (Day 20 · migration)

First, what breaks. In SDK v2, `from mcp.server.fastmcp import FastMCP` raises `ModuleNotFoundError`. The class is now `MCPServer` in `mcp.server.mcpserver`. Transport settings moved from the constructor to `run()`, `streamablehttp_client` became `streamable_http_client`, and `httpx` became `httpx2`. An unpinned `pip install mcp` in a Dockerfile is an outage waiting for the next build.

The plan:

1.  **Pin** every server to its current version today.
2.  **Inventory** each server: SDK version, protocol revision, and whether it uses sessions, sampling, roots or logging. The last three are deprecated with at least a twelve-month window.
3.  **Clients first.** The v2 `Client` defaults to `mode="auto"`. It probes `server/discover` and falls back to `initialize`, so one client talks to both generations.
4.  **Two pools at the gateway.** Legacy servers keep sticky routing because they still hold sessions. Migrated servers go to plain round robin.
5.  **Per server:** move state to handles, upgrade, run contract tests on the tool schemas, canary, then remove stickiness.

What I would tell the reviewer: the upgrade is not the risk. The risk is a server that silently depended on its session for state.

### Q5. The agent in your 50k-employee assistant can see all 320 tools from 40 servers. What does that cost, and what do you do about it? (Day 30 · cost)

I measured 111 tokens for a small tool definition in the lab. Real enterprise tools are often larger. At 111, 320 tools is about 35,500 input tokens on every model turn of every agent request.

With the capstone numbers, 8.8M requests a month, 20% routed to the agent and three model turns each, that is about 188 billion tokens a month for definitions alone. At a placeholder 0.50 per million that is 93,800 a month, or 26,300 if 80% of calls hit a prompt cache with a 90% read discount.

| Exposure         | Tools in prompt | Tokens a turn | No cache | Cached |
|------------------|-----------------|---------------|----------|--------|
| Every tool       | 320             | 35,520        | 93,773   | 26,256 |
| Per-role toolset | 25              | 2,775         | 7,326    | 2,051  |
| Tool search      | 8               | 888           | 2,735    | 2,735  |

Two things to say out loud. Cost is the smaller problem: a model choosing among 320 similar tools picks the wrong one more often, and the context left for evidence shrinks. And the cheapest row per turn is not the cheapest overall. Tool search changes the tool block per request, so I modelled it as uncacheable with half an extra turn, and it comes out above the cached per-role set.

My design: per-role toolsets enforced at the gateway as the default, and tool search only for the long tail.

### Q6. Size the tool plane for 50k employees. Where is the real bottleneck? (Day 30 · capacity)

The arithmetic first. 50,000 users at 8 queries a day is 400,000 requests. 20% are actions with two tool calls each, so 160,000 tool calls a day. If 18% of the day falls in the busiest hour and the peak second is twice that hour's average, the peak is 16 calls a second. At 40 calls a second per replica that is one replica. I run two per zone for N+1, not for throughput.

So the MCP pool is not the bottleneck. Three things are.

- **Back-end limits.** The HR and ticketing systems have their own API quotas, and they were sized for humans clicking, not for agents. Each back end gets a bulkhead: its own concurrency cap and queue, so one slow system cannot hold every worker.
- **Discovery traffic.** With no list cache it is 6 million requests a day, about 37 times the real tool calls.
- **The prompt.** The token cost from the previous question is larger than the compute for the pool.

I would state each assumption, then say which one I would measure first: tool calls per action, because it multiplies everything.

### Q7. It is 10:00 IST and the HR system behind get_leave_balance is down. What does the assistant do? (Day 30 · failure)

Degrade one capability and keep the rest.

- **Fail fast.** A short timeout on the tool and a circuit breaker per back end. Without the breaker, every agent worker waits on a dead system at the busiest hour and the outage spreads to questions that never needed HR.
- **Tell the model the truth.** The tool returns a structured error that says the system is unavailable and whether a retry is useful. The agent says that to the user. It must not fall back to answering a balance from retrieved policy text, and the eval set should contain that case.
- **Keep reads of documents working.** "How many days of earned leave do I get" is a policy question and RAG still answers it.
- **Writes.** A leave request that timed out is "unknown", not "failed". It carries an idempotency key and goes to reconciliation, which is the Day 49 rule.
- **Stop offering it.** While the breaker is open the gateway can drop the tool from the list. With a TTL of minutes, clients catch up within that window.

In the NFR table this is one line: availability is stated per capability. Document Q&A has one target and each action has the target of its back end.

### Q8. The CIO asks why you will not just plug in all 40 MCP servers this quarter. Two minutes, no jargon. (Day 30 · stakeholder)

"Think of the assistant as a new employee. On day one we could give them a key to every system in the company. They would spend the first part of every task reading 320 instruction sheets to find the right one, they would sometimes pick the wrong one, and if someone tricked them, every door would be open.

So we give keys by role. An HR assistant gets about 25 tools. Every use goes through one front desk that checks who is asking, writes it down and can switch a tool off in a minute.

It is also cheaper. Reading all the instruction sheets on every task would cost roughly ten times what the role-based set costs, on our current numbers.

The plan is three waves. Read-only tools for HR and IT first. Then tools that make changes, starting with tickets, where a mistake is easy to undo. Then the long tail, on request. Each wave has a test set that must pass before it goes live."

For the architect: you described least privilege, a gateway, token cost and a phased rollout with eval gates, and used none of those words.

## Design scenario

### Add actions to the 50k-employee knowledge assistant

The Day 30 assistant answers questions from documents. The business now wants it to act: check leave, raise tickets, reset access, look up assets. There are 40 internal systems, 12 employee roles and three regions (India, EU, US). India DPDP and EU residency apply. Two of the tools move money (expense approval, vendor payment hold). Take 25 minutes on paper, then compare.

**Produce:** a one-page HLD of the tool plane, the NFR table, the rollout order, and the two riskiest assumptions.

**Outline to compare against**

1.  **Topology.** One MCP gateway per region, with servers in the same region as the system they wrap. A user's request is served by their home region's gateway. No cross-region tool calls for personal data.
2.  **Identity.** The user's token is verified at the gateway and exchanged per server. Servers check the audience. The agent has no standing credential of its own for user-scoped tools.
3.  **Exposure.** 12 role toolsets of about 25 tools, held as reviewed configuration. Tool search for the tail. Lists are `private` with a TTL of minutes.
4.  **State.** Servers are stateless and run two per zone. Handles live in a regional store with expiry and are bound to the caller.
5.  **Writes.** Every write tool takes an idempotency key. The two money tools need human approval on a server-owned page, which was Day 40.
6.  **NFRs.** Availability per capability. p95 added latency of the gateway hop. Revocation time for a tool, which is the list TTL. Audit retention per region.
7.  **Rollout.** Read-only HR and IT, then ticket writes, then money tools last. Each wave has an eval gate: right tool chosen, no duplicate write, refusal when the back end is down.
8.  **Riskiest assumptions.** That back-end API quotas can take agent traffic at 10:00 IST. That role-to-toolset mapping exists in the identity system at all. Many companies have 12 roles on paper and 400 groups in the directory.

## Lab (60 to 75 min): break a stateless pool, then price the tool plane

Three files. `mcp_replica.py` is a stateless MCP server. `tool_plane_drill.py` starts two replicas and round-robins across them. `tool_plane_model.py` is standard library only. No model, no key, no GPU, no Docker, no WSL2. The replicas listen on 127.0.0.1 ports 8101 and 8102.

### Setup (PowerShell)

```powershell
mkdir day51; cd day51
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
python -m pip install "mcp==2.3.0"
# save the three files below into this folder, then:
python tool_plane_drill.py
python tool_plane_model.py
```

If activation is blocked, run `Set-ExecutionPolicy -Scope Process RemoteSigned` in that window first. If Windows Firewall asks about Python, you can decline: the lab only uses 127.0.0.1.

### Part A · mcp_replica.py and tool_plane_drill.py (45 min)

Read the replica first. The only difference between the failing run and the passing run is where `_put` and `_get` keep the handle.

```python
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
```

```python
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
```

### Expected output

```text
1 and 2. A handle minted on one replica, used on the next
  negotiated protocol version: 2026-07-28
  store=memory  follow-up calls ok= 0  failed=10   first error: Error executing tool export_status
  store=shared  follow-up calls ok=10  failed= 0

3. tools/list caching
  ttlMs=0      client asked 50 times, replica answered 50 tools/list requests
  ttlMs=60000  client asked 50 times, replica answered  1 tools/list requests

  tools/list payload: 2681 characters for 6 tools, about 111 tokens a tool at 4 characters a token
  Put that per-tool figure into TOKENS_PER_TOOL in tool_plane_model.py.
```

The error text is generic. My `ValueError` named the replica, and that detail did not reach the client in this run. Plan your tool errors as structured results if the model needs to act on them. I ran this on Linux with Python 3.13 and `mcp` 2.3.0, not on Windows. The code uses only `subprocess`, sockets and SQLite, so I expect the same result there.

### Part B · tool_plane_model.py (20 min)

```python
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
```

### Expected output

```text
Requests a month               8,800,000
Agent requests a month         1,760,000

Exposure                             tools  tokens/turn    tokens/month   no cache    cached
A  every tool from 40 servers          320       35,520 187,545,600,000     93,773    26,256
B  per-role toolset                     25        2,775  14,652,000,000      7,326     2,051
C  tool search, 3 meta + 5 loaded        8          888   5,470,080,000      2,735     2,735

Cost is in the currency of PRICE_IN_PER_M, per month, for tool definitions only.

Tool calls a day                 160,000
Peak tool calls a second            16.0
Replicas for peak                      1
Replicas with N+1, 2 zones             2

tools/list a day, ttl     0s    6,000,000
tools/list a day, ttl    60s    1,440,000
tools/list a day, ttl  3600s       24,000
```

### Questions to answer in your notes

1.  In experiment 1 every follow-up failed. With random routing it would be about half. Which is worse to debug, and why?
2.  The lab marks `tools/list` as `public`. Name one tool in your own projects whose visibility depends on the caller. What should its scope be?
3.  Change `TOKENS_PER_TOOL` to 300 and `CACHE_HIT_RATE` to 0.5. Does the ranking of the three options change?
4.  At what value of `RPS_PER_REPLICA` does the pool need a third replica for throughput? What does that tell you about where to spend load-testing time?

### Stretch goals

1.  **Bind the handle to the caller.** Add a `caller` argument to both tools as a stand-in for a verified identity, store it with the handle, and refuse a status call from a different caller. Then write two sentences on why a real server must take the identity from the token and not from an argument.
2.  **Break the cache on purpose.** Start replica A with `--ttl-ms 60000`, remove a tool, restart it, and show that the client still lists the old tool until the TTL passes. Measure the delay and write it as an NFR: "a removed tool disappears from clients within N seconds".

## Decision to defend

### ADR-051: Tool exposure and MCP gateway for the knowledge assistant

Title
:   Tool exposure and MCP gateway for the knowledge assistant

Status
:   Proposed · 2026-11-29

Context
:   The assistant serves 50k employees and is gaining actions. 40 internal systems are being wrapped as MCP servers, about 320 tools. Half the servers still run SDK v1 with sessions. On our assumptions, exposing every tool costs about 35,500 input tokens a model turn. Peak tool traffic is about 16 calls a second, so compute is not the constraint.

Options
:   (A) Agents connect to every server directly and see every tool. (B) An MCP gateway per region with per-role toolsets of about 25 tools, token exchange per server, and lists cached with `cacheScope` private and a TTL of minutes. (C) As B, but tool search for everything and no fixed toolsets.

Decision
:   B, with tool search added for the long tail only. Servers must be stateless on the 2026-07-28 revision before they join the round-robin pool. Legacy servers stay on a sticky pool with an end date. Authorisation is checked on every call and never inferred from the cached list. The gateway image is pinned by digest.

Consequences
:   + The prompt carries about 2,800 tokens of tool definitions and not 35,500, and that block is stable enough to cache. One place for audit, rate limits and the kill switch. Replicas can be added or lost without client impact. − The gateway is a new tier to run in three regions, and a compromise of it is a compromise of every tool. Toolsets are configuration that someone must own and review. Removing a tool takes up to the TTL to reach clients. Not solved: whether the model picks the right tool among 25. That needs an eval set per role.

## Read if you have 30 more minutes

- [MCP 2026-07-28 release post](https://blog.modelcontextprotocol.io/posts/2026-07-28/). Read the parts on load balancers, routing headers and handles. It is the source for Q1 and Q3.
- [MCP 2026-07-28 changelog](https://modelcontextprotocol.io/specification/2026-07-28/changelog). The complete list of what was removed and deprecated. Use it as the checklist for Q4.
- [MCP Python SDK v1 to v2 migration guide](https://py.sdk.modelcontextprotocol.io/migration/). Import, transport and client changes. Long, so search it for the names your servers use.

### Repos to skim

- [modelcontextprotocol/python-sdk](https://github.com/modelcontextprotocol/python-sdk). Read `src/mcp/server/caching.py` and `src/mcp/client/caching.py` for the cache scope and partition rules. PyPI release 2.3.0 on 2 Oct 2026.
- [IBM/mcp-context-forge](https://github.com/IBM/mcp-context-forge). An MCP gateway and registry from IBM, and the natural one to name in a watsonx conversation. Look at how it federates servers and where it enforces auth. PyPI release 1.1.2 on 25 Nov 2026.
- [PrefectHQ/fastmcp](https://github.com/PrefectHQ/fastmcp). The standalone framework. Compare its server composition and proxying with the official SDK. PyPI release 4.2.6 on 25 Nov 2026.
- [BerriAI/litellm](https://github.com/BerriAI/litellm). Model gateway that also fronts MCP servers. Look at the MCP gateway docs and the `mcp_tool_search` setting from v1.101.0. PyPI release 1.111.1 on 29 Nov 2026. Pin it.

## Tomorrow

**Day 52:** revision drill on Day 23 (model serving and gateways) and Day 19 (agent memory).

## Sources

- https://modelcontextprotocol.io/specification/2026-07-28/changelog
- https://blog.modelcontextprotocol.io/posts/2026-07-28/
- https://py.sdk.modelcontextprotocol.io/migration/
- https://pypi.org/project/mcp/
- https://pypi.org/project/fastmcp/
- https://pypi.org/project/mcp-contextforge-gateway/
- https://pypi.org/project/litellm/
- https://docs.litellm.ai/release_notes/v1.108.0/v1-108-0
- https://docs.litellm.ai/release_notes/v1.101.0/v1-101-0

Checked through PyPI metadata and search results, not by opening the GitHub pages: the four repositories above. GitHub's API was not reachable from this run, so I have no star counts or last-commit dates, only PyPI release dates. The migration guide was read in part. The cache behaviour, the client API and the error text come from the installed 2.3.0 package and the lab run. I did not read IBM's watsonx pages or the MCP authorization page in this run.

## Lab files in this folder

- [`lab/mcp_replica.py`](lab/mcp_replica.py)
- [`lab/tool_plane_drill.py`](lab/tool_plane_drill.py)
- [`lab/tool_plane_model.py`](lab/tool_plane_model.py)
- [`lab/requirements.txt`](lab/requirements.txt)
