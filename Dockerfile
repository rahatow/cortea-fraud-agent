# Cortea fraud-risk agent: deterministic core + local working-papers UI.
#   docker build -t cortea-fraud-agent .
#   docker run --rm --network none cortea-fraud-agent run --ledger sample/ledger.csv --records sample/records --out /tmp/out
#   docker run --rm --network none -v "$PWD/client:/data:ro" -v "$PWD/out:/out" cortea-fraud-agent \
#       run --ledger /data/ledger.csv --records /data/records --out /out
#   docker run --rm -p 127.0.0.1:8765:8765 -v "$PWD/out:/out:ro" cortea-fraud-agent serve --out /out --host 0.0.0.0
# Core: Python 3.9 standard library only, no AI, no network at run time, no keys.
# The image adds one optional package for the UI server: aikido_zen (runtime protection, off by default).
# Build stage: wheels for the optional runtime protection (pytricia needs a C compiler).
FROM python:3.9 AS wheels
COPY requirements-aikido.txt /tmp/
RUN pip wheel --no-cache-dir --no-deps -r /tmp/requirements-aikido.txt -w /wheels

FROM python:3.9-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

# Optional runtime protection for `serve` (off unless AIKIDO_BLOCK is set or --aikido is given). The core does not use it.
COPY --from=wheels /wheels /tmp/wheels
RUN pip install --no-cache-dir --no-index --find-links /tmp/wheels aikido_zen==1.2.38 && rm -rf /tmp/wheels

COPY cortea_fraud_agent/ /app/cortea_fraud_agent/
COPY ui/ /app/ui/
COPY sample/ /app/sample/
COPY tests/ /app/tests/
COPY README.md METHODOLOGY.md REPRODUCE.md LICENSE docker-compose.yml reproduce_practice.sh /app/

RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin auditor \
    && mkdir -p /out && chown auditor:auditor /out

USER auditor
EXPOSE 8765
ENTRYPOINT ["python3", "-m", "cortea_fraud_agent"]
CMD ["--help"]
