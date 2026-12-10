# References

Sources used for the A2A and agent-service design.

## A2A protocol and SDK

- [A2A Python SDK (a2a-python)](https://github.com/a2aproject/a2a-python): the SDK used here (a2a-sdk 1.x).
- [v0.3 to v1.0 migration guide](https://github.com/a2aproject/a2a-python/blob/main/docs/migrations/v1_0/README.md): route factories replace `A2AStarletteApplication`; `AgentInterface` holds the URL; the two mutually exclusive streaming patterns.
- [a2a-sdk on PyPI](https://pypi.org/project/a2a-sdk/): versions and extras (`http-server`).
- [A2A specification](https://a2a-protocol.org/latest/specification/): agent card, JSON-RPC binding, task lifecycle.
- [AWS AgentCore A2A contract](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-a2a-protocol-contract.html): a hosted example of the card path and JSON-RPC over HTTP.

## A2A vs MCP

- [WorkOS: MCP vs A2A](https://workos.com/blog/mcp-vs-a2a)
- [Composio: MCP vs A2A](https://composio.dev/blog/mcp-vs-a2a-everything-you-need-to-know)
- [DigitalOcean: A2A vs MCP](https://www.digitalocean.com/community/tutorials/a2a-vs-mcp-ai-agent-protocols)

MCP connects an agent to tools; A2A connects agents. They are complementary. These sources do not say a product backend should call a single agent over A2A; that is a choice, not a requirement.

## Agent as a separate service

- [LangChain Agent Server](https://docs.langchain.com/langsmith/agent-server): the managed alternative to a custom service.
- [Railway: deploy a LangGraph agent backend](https://railway.com/guides/langgraph-agent-backend): FastAPI-fronted agent with Postgres checkpoints.
- [Hackernoon: separate AI agents from your application backend](https://hackernoon.com/agent-graph-engineering-part-2-how-to-separate-ai-agents-from-your-application-backend)
- [LangChain forum: self-hosted multi-agent deployment](https://forum.langchain.com/t/how-should-i-deploy-a-self-hosted-multi-agent-system/3413): start with a single deployment.

## MCP servers (FastMCP) and RAG as a tool

- [FastMCP: HTTP deployment](https://gofastmcp.com/docs/deployment/http): `run(transport="http")`, serving at `/mcp`, binding `0.0.0.0` in a container.
- [pgEdge: RAG server vs MCP server](https://www.pgedge.com/blog/rag-servers-vs-mcp-servers-choosing-the-right-approach-for-ai-powered-database-access): why to expose narrow retrieval, not raw SQL, to a model.
- [DZone: RAG, vector databases and MCP](https://dzone.com/articles/rag-vector-databases-and-mcp): wrapping a vector store in an MCP server for reuse.

## Why not Airflow for ingest

- [Running Airflow in Docker](https://airflow.apache.org/docs/apache-airflow/3.0.6/howto/docker-compose/index.html): asks for at least 4 GB of Docker memory (ideally 8 GB) and runs several services.

Note: the migration guide was read in full. The other pages were only seen as web-search results, so check them before relying on details.
