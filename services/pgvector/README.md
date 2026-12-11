# pgvector

Postgres 17 with the `vector` extension (`pgvector/pgvector:pg17`). `initdb/01-vector.sql` creates the extension and `initdb/02-memorydb.sql` creates the `memorydb` database (long-term agent memory) the first time the data volume is initialised; memory-mcp also creates `memorydb` itself on older volumes. Compose publishes host port 5433 for development; user, password and database are `postgres` / `postgres` / `vectordb`.
