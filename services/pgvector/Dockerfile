FROM pgvector/pgvector:pg17

# Scripts in this folder run once, when the data directory is first created.
COPY initdb/ /docker-entrypoint-initdb.d/
