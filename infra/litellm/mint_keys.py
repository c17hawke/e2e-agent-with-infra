"""Create or update the per-service LiteLLM virtual keys from key_policies.json.

    export LITELLM_MASTER_KEY=sk-...          # the gateway's master key (from infra/litellm/.env)
    uv run --no-project python infra/litellm/mint_keys.py [--dry-run] [--url http://localhost:4000]

For each service alias in key_policies.json:
- if no key with that alias exists, it calls /key/generate and prints ``ENV_VAR=sk-...``. Put
  that line in infra/litellm/.env yourself, then run ``docker compose up -d``.
- if one exists, it applies the policy to it with /key/update (the key itself does not change).

MCP server and agent names are resolved to the gateway's ids (config entries get generated
ids). Standard library only, so it needs no project. It never reads any .env file.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

POLICIES = Path(__file__).with_name("key_policies.json")
SPECIAL = {"no-mcp-servers", "no-default-models"}


class Gateway:
    def __init__(self, url: str, master_key: str) -> None:
        self.url = url.rstrip("/")
        self.headers = {"Authorization": f"Bearer {master_key}", "content-type": "application/json"}

    def call(self, method: str, path: str, body: dict | None = None) -> Any:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.url + path, data, self.headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            raise SystemExit(f"{method} {path} -> HTTP {e.code}: {e.read().decode()[:500]}") from e

    def ids_by_name(self) -> tuple[dict[str, str], dict[str, str]]:
        """(MCP server name -> server_id, agent name -> agent_id)."""
        servers = self.call("GET", "/v1/mcp/server")
        servers = servers if isinstance(servers, list) else servers.get("data", [])
        mcp = {}
        for s in servers:
            for name in (s.get("server_name"), s.get("alias")):
                if name:
                    mcp[name] = s["server_id"]
        agents = self.call("GET", "/v1/agents")
        if isinstance(agents, dict):
            agents = agents.get("data", agents.get("agents", []))
        return mcp, {a["agent_name"]: a["agent_id"] for a in agents if a.get("agent_name")}

    def key_token(self, alias: str) -> str | None:
        query = urllib.parse.urlencode({"key_alias": alias, "return_full_object": "true"})
        keys = self.call("GET", f"/key/list?{query}").get("keys", [])
        for k in keys:
            if isinstance(k, dict) and k.get("key_alias") == alias:
                return k.get("token")
        return None


def _resolve(names: list[str], ids: dict[str, str], kind: str) -> list[str]:
    out = []
    for name in names:
        if name in SPECIAL:
            out.append(name)
        elif name in ids:
            out.append(ids[name])
        else:
            raise SystemExit(f"Unknown {kind} {name!r}; the gateway has {sorted(ids)}")
    return out


def payload(policy: dict, mcp_ids: dict[str, str], agent_ids: dict[str, str]) -> dict:
    permission: dict[str, list[str]] = {}
    if policy.get("mcp_servers"):
        permission["mcp_servers"] = _resolve(policy["mcp_servers"], mcp_ids, "MCP server")
    if policy.get("agents"):  # left out (not []) when the service calls no agent
        permission["agents"] = _resolve(policy["agents"], agent_ids, "agent")
    body: dict[str, Any] = {
        "key_alias": policy["alias"],
        "models": policy["models"],
        "object_permission": permission,
        "metadata": {"service": policy["alias"], "managed_by": "infra/litellm/mint_keys.py"},
    }
    for field in ("rpm_limit", "tpm_limit", "max_budget", "budget_duration"):
        if field in policy:
            body[field] = policy[field]
    return body


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default=os.environ.get("LITELLM_URL", "http://localhost:4000"))
    parser.add_argument("--dry-run", action="store_true", help="print payloads, change nothing")
    args = parser.parse_args()
    policies = json.loads(POLICIES.read_text(encoding="utf-8"))["keys"]

    if args.dry_run:
        names = {n: f"<id of {n}>" for p in policies for n in p["mcp_servers"] + p["agents"]}
        for p in policies:
            print(f"# {p['env']}\n{json.dumps(payload(p, names, names), indent=2)}")
        return

    master_key = os.environ.get("LITELLM_MASTER_KEY")
    if not master_key:
        raise SystemExit("Set LITELLM_MASTER_KEY in your shell (not in a file) first.")
    gw = Gateway(args.url, master_key)
    mcp_ids, agent_ids = gw.ids_by_name()
    new_lines = []
    for p in policies:
        body = payload(p, mcp_ids, agent_ids)
        token = gw.key_token(p["alias"])
        if token:
            gw.call("POST", "/key/update", {"key": token, **body})
            print(f"updated  {p['alias']} (key unchanged)", file=sys.stderr)
        else:
            key = gw.call("POST", "/key/generate", body)["key"]
            print(f"created  {p['alias']}", file=sys.stderr)
            new_lines.append(f"{p['env']}={key}")
    if new_lines:
        print("\n# Add to infra/litellm/.env, then: docker compose up -d", file=sys.stderr)
        print("\n".join(new_lines))


if __name__ == "__main__":
    main()
