# pgvector

Postgres 17 with the `vector` extension (`pgvector/pgvector:pg17`). `initdb/01-vector.sql` creates the extension the first time the data volume is initialised. Compose publishes host port 5433 for development; user, password and database are `postgres` / `postgres` / `vectordb`.
