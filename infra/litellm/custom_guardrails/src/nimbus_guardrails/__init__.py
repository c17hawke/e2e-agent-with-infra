"""Custom LiteLLM guardrails for the Nimbus gateway.

infra/litellm/compose.yml mounts this folder at /app/nimbus_guardrails, next to config.yaml,
and config.yaml points at the classes (``guardrail: nimbus_guardrails.<module>.<Class>``).
LiteLLM loads each module file by path, so the modules must not import each other.
"""
