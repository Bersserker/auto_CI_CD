FROM ghcr.io/astral-sh/uv:0.11.7 AS uv
FROM credit-backend:observability
USER root
COPY --from=uv /uv /usr/local/bin/uv
RUN uv pip install --python /app/.venv/bin/python evidently==0.7.17
USER app
