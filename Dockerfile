FROM python:3.13-slim

WORKDIR /app

COPY pyproject.toml README.md /app/
COPY src /app/src
COPY mimir-service.sh /app/

RUN python3 -m pip install --upgrade pip \
  && pip install . \
  && groupadd --gid 10001 mimir \
  && useradd --uid 10001 --gid 10001 --create-home --shell /usr/sbin/nologin mimir \
  && mkdir -p /run \
  && chown -R mimir:mimir /run /app \
  && chmod 755 /app/mimir-service.sh

USER mimir

ENV HOME=/home/mimir

ENTRYPOINT ["/app/mimir-service.sh"]
