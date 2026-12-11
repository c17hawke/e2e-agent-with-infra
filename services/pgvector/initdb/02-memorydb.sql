-- Long-term agent memory (memory-mcp, LangGraph store). memory-mcp also creates it at startup
-- when missing, because this script only runs on a fresh data volume.
CREATE DATABASE memorydb;
\connect memorydb
CREATE EXTENSION IF NOT EXISTS vector;
