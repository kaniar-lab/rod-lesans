FROM python:3.12-slim

RUN useradd --create-home --uid 1000 rodlesans
WORKDIR /app

COPY pyproject.toml ./
COPY rodlesans ./rodlesans
COPY migrations ./migrations
RUN pip install --no-cache-dir -e .

USER rodlesans
EXPOSE 8000
CMD ["uvicorn", "rodlesans.api:app", "--host", "0.0.0.0", "--port", "8000"]
