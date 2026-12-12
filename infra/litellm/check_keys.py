"""Check that each per-service LiteLLM key can reach exactly what key_policies.json allows.

    # the keys in your shell (not in a file), e.g. the lines mint_keys.py printed:
    export AGENT_LITELLM_API_KEY=sk-... BACKEND_LITELLM_API_KEY=sk-... ...
    uv run --no-project python infra/litellm/check_keys.py [--url http://localhost:4000]

For every policy whose env var is set, it probes the running gateway with that key:
- models: ``GET /v1/models`` must list exactly the policy's models;
- MCP: for every MCP server named in any policy, ``initialize`` + ``tools/list`` on
  ``/mcp/<server>``: allowed = the server's tools come back, denied = an error or no tools;
- agents: a JSON-RPC ``GetTask`` for a bogus task on ``/a2a/<agent>``: allowed = the request
  reaches the agent (any JSON-RPC answer), denied = the gateway refuses it (401/403);
- limits: ``GET /key/info`` shows the policy's rpm / tpm / budget.
No model is called and nothing is changed. Keys are never printed. Exit code 1 on any FAIL.
Standard library only, so it needs no project. It never reads any .env file.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

POLICIES = Path(__file__).with_name("key_policies.json")
SPECIAL = {"no-mcp-servers", "no-default-models"}
MCP_ACCEPT = "application/json, text/event-stream"


class Probe:
    def __init__(self, url: str, key: str) -> None:
        self.url = url.rstrip("/")
        self.key = key

    def request(
        self, method: str, path: str, body: Any = None, headers: dict[str, str] | None = None
    ) -> tuple[int, dict[str, str], str]:
        data = json.dumps(body).encode() if body is not None else None
        hdrs = {"Authorization": f"Bearer {self.key}", "content-type": "application/json"}
        hdrs |= headers or {}
        req = urllib.request.Request(self.url + path, data, hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.status, dict(resp.headers), resp.read().decode(errors="replace")
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers or {}), e.read().decode(errors="replace")
        except urllib.error.URLError as e:
            raise SystemExit(f"Cannot reach the gateway at {self.url}: {e.reason}") from e

    def models(self) -> set[str] | str:
        status, _, text = self.request("GET", "/v1/models")
        if status != 200:
            return f"HTTP {status}"
        return {m["id"] for m in json.loads(text).get("data", [])}

    def mcp_tools(self, server: str) -> int | str:
        """Number of tools the key sees on the server, or the error that stopped it."""
        path = f"/mcp/{server}"
        headers = {"Accept": MCP_ACCEPT, "x-litellm-api-key": f"Bearer {self.key}"}
        init = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "check_keys", "version": "1"},
            },
        }
        status, resp_headers, text = self.request("POST", path, init, headers)
        if status != 200:
            return f"initialize HTTP {status}"
        session = {k.lower(): v for k, v in resp_headers.items()}.get("mcp-session-id")
        if session:
            headers["mcp-session-id"] = session
        self.request(
            "POST", path, {"jsonrpc": "2.0", "method": "notifications/initialized"}, headers
        )
        status, _, text = self.request(
            "POST", path, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, headers
        )
        if status != 200:
            return f"tools/list HTTP {status}"
        message = _jsonrpc_message(text)
        if "error" in message:
            return f"tools/list error: {str(message['error'])[:120]}"
        return len(message.get("result", {}).get("tools", []))

    def agent_reachable(self, agent: str) -> bool | str:
        body = {"jsonrpc": "2.0", "id": 1, "method": "GetTask", "params": {"id": "check-keys"}}
        status, _, text = self.request("POST", f"/a2a/{agent}", body)
        if status in (401, 403):
            return False
        if status == 200 and '"jsonrpc"' in text:
            return True  # the agent answered (a JSON-RPC result or error): access was granted
        return f"HTTP {status}: {text[:120]}"

    def key_info(self) -> dict[str, Any] | str:
        status, _, text = self.request("GET", "/key/info")
        if status != 200:
            return f"HTTP {status}"
        data = json.loads(text)
        return data.get("info", data)


def _jsonrpc_message(text: str) -> dict[str, Any]:
    """A JSON body, or the last ``data:`` line of an SSE body."""
    text = text.strip()
    if text.startswith("{"):
        return json.loads(text)
    for line in reversed(text.splitlines()):
        if line.startswith("data:"):
            return json.loads(line[5:].strip())
    return {}


def check(policy: dict, probe: Probe, all_servers: list[str], all_agents: list[str]) -> int:
    failures = 0

    def report(ok: bool, what: str, detail: str = "") -> None:
        nonlocal failures
        failures += not ok
        print(f"  {'PASS' if ok else 'FAIL'}  {what}{f'  ({detail})' if detail else ''}")

    want_models = {m for m in policy["models"] if m not in SPECIAL}
    got = probe.models()
    report(got == want_models, f"models = {sorted(want_models) or 'none'}", f"got {got}")

    allowed_servers = set(policy.get("mcp_servers", [])) - SPECIAL
    for server in all_servers:
        tools = probe.mcp_tools(server)
        reachable = isinstance(tools, int) and tools > 0
        expected = server in allowed_servers
        report(
            reachable == expected,
            f"mcp {server}: {'allowed' if expected else 'denied'}",
            f"{tools} tools" if isinstance(tools, int) else tools,
        )

    allowed_agents = set(policy.get("agents", []))
    for agent in all_agents:
        reached = probe.agent_reachable(agent)
        expected = agent in allowed_agents
        report(
            reached is expected,
            f"agent {agent}: {'allowed' if expected else 'denied'}",
            "" if isinstance(reached, bool) else reached,
        )

    info = probe.key_info()
    if isinstance(info, str):
        report(False, "key info readable", info)
    else:
        for field in ("rpm_limit", "tpm_limit", "max_budget"):
            if field in policy:
                report(
                    info.get(field) == policy[field],
                    f"{field} = {policy[field]}",
                    f"got {info.get(field)}",
                )
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default=os.environ.get("LITELLM_URL", "http://localhost:4000"))
    args = parser.parse_args()
    policies = json.loads(POLICIES.read_text(encoding="utf-8"))["keys"]
    all_servers = sorted({s for p in policies for s in p["mcp_servers"]} - SPECIAL)
    all_agents = sorted({a for p in policies for a in p["agents"]})

    failures = checked = 0
    for policy in policies:
        key = os.environ.get(policy["env"], "").strip()
        if not key:
            print(f"SKIP  {policy['alias']}: {policy['env']} is not set in this shell")
            continue
        checked += 1
        print(f"{policy['alias']} ({policy['env']})")
        failures += check(policy, Probe(args.url, key), all_servers, all_agents)

    if not checked:
        raise SystemExit("No key set: export the *_LITELLM_API_KEY variables in your shell first.")
    print(f"\n{failures} failure(s)" if failures else "\nAll checks passed.")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
