FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml .
COPY frp_token_maker/ ./frp_token_maker/

RUN pip install --no-cache-dir -e ".[test]"

COPY tests/ ./tests/

# The real command (with --openapi) is in tests/docker-compose.yaml.
CMD ["pytest", "--mcp-tools=http://mcp-server:8000", "tests/"]
