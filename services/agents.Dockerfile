# Image chung cho 3 MCP server và research-agent (tiết kiệm đĩa). Mỗi service chạy một module.
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv
COPY agents-requirements.txt .
RUN pip install -r agents-requirements.txt
COPY common ./common
COPY mcp-data ./mcp_data
COPY mcp-knowledge ./mcp_knowledge
COPY mcp-actions ./mcp_actions
COPY research-agent ./research_agent
RUN useradd -u 10001 -m app
USER app
EXPOSE 8000
