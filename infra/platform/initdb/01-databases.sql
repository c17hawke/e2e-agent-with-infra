-- Runs once, on the first start of platform-postgres (empty volume).
-- One database per platform tool; app data stays in the separate pgvector container.
CREATE DATABASE langfuse;
CREATE DATABASE litellm;
