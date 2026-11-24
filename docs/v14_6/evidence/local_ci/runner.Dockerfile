FROM python:3.13
COPY --from=docker:cli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=docker/buildx-bin /buildx /usr/libexec/docker/cli-plugins/docker-buildx
RUN apt-get update -qq && apt-get install -y -qq postgresql-client rsync >/dev/null && rm -rf /var/lib/apt/lists/*
