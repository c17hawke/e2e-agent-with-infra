"""Create the agent prompts in Langfuse (label ``production``) if they do not exist yet.

Run with ``uv run seed-prompts`` or ``docker compose run --rm seed-prompts``. Idempotent:
an existing prompt is left alone, so edits made in the Langfuse UI are never overwritten.
Pass ``--force`` to push the built-in defaults as a new version anyway.
"""

from __future__ import annotations

import argparse
import sys

from agent_service.prompts import DEFAULT_PROMPTS
from agent_service.tracing import get_langfuse


def _exists(langfuse, name: str) -> bool:
    try:
        langfuse.get_prompt(name, label="production", type="text", cache_ttl_seconds=0)
        return True
    except Exception:  # the SDK raises NotFoundError (and others) when the prompt is missing
        return False


def seed(langfuse, force: bool = False) -> list[str]:
    """Create missing prompts; return the names that were created."""
    created = []
    for name, text in DEFAULT_PROMPTS.items():
        if not force and _exists(langfuse, name):
            print(f"  = {name} (exists)")
            continue
        langfuse.create_prompt(
            name=name,
            prompt=text,
            type="text",
            labels=["production"],
            tags=["agent-service"],
            commit_message="Seeded from agent_service.prompts defaults",
        )
        created.append(name)
        print(f"  + {name}")
    return created


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="push defaults as a new version")
    args = parser.parse_args()

    langfuse = get_langfuse()
    if langfuse is None:
        sys.exit("LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY are not set.")
    if not langfuse.auth_check():
        sys.exit("Langfuse rejected the keys (or is not reachable at LANGFUSE_BASE_URL).")
    created = seed(langfuse, force=args.force)
    langfuse.flush()
    print(f"Done: {len(created)} created, {len(DEFAULT_PROMPTS) - len(created)} kept.")


if __name__ == "__main__":
    main()
