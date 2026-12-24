# syntax=docker/dockerfile:1
FROM ubuntu:24.04 AS appleauth
ARG APPLE_AUTH_REV=e262cd68a79be35258e85d859918bbdb5cdfe745
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates git cmake ninja-build g++ pkg-config libmbedtls-dev \
      libcurl4-gnutls-dev libplist-dev nlohmann-json3-dev libzip-dev zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*
RUN git init -q /src && cd /src \
    && git fetch -q --depth 1 https://github.com/apple-auth/apple-auth.git "$APPLE_AUTH_REV" \
    && git checkout -q FETCH_HEAD
COPY patches/apple-auth-native-login.patch /tmp/
RUN cd /src && git apply --check /tmp/apple-auth-native-login.patch \
    && git apply /tmp/apple-auth-native-login.patch
RUN cd /src && cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release \
      -DAPPLE_AUTH_WITH_TESTFLIGHT=ON -DAPPLE_AUTH_BUILD_EXAMPLES=ON \
      -DBUILD_SHARED_LIBS=ON -DCMAKE_INSTALL_PREFIX=/opt/apple-auth \
    && cmake --build build && cmake --install build

FROM golang:1.26-bookworm AS unfairplay
ARG UNFAIRPLAY_REV=ff1743a2983a81f4b4f6dcd0742786b92f4bc524
RUN git init -q /src && cd /src \
    && git fetch -q --depth 1 https://github.com/DrWhax/unfairplay.git "$UNFAIRPLAY_REV" \
    && git checkout -q FETCH_HEAD \
    && CGO_ENABLED=0 go build -trimpath -o /out/unfairplay ./cmd/unfairplay \
    && CGO_ENABLED=0 GOOS=darwin GOARCH=arm64 go build -trimpath -o /out/unfairplay-macos-arm64 ./cmd/unfairplay

# docker build --target mac-tool --output mac-tool .
FROM scratch AS mac-tool
COPY --from=unfairplay /out/unfairplay-macos-arm64 /unfairplay

FROM ubuntu:24.04 AS python
ARG TLDUMP_REV=e9fc88f876259a5d3092e5d9a0c8ba578f29e995
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates git gcc python3-dev python3-venv \
    && rm -rf /var/lib/apt/lists/*
RUN git init -q /opt/tldump && cd /opt/tldump \
    && git fetch -q --depth 1 https://github.com/madrik1337/tldump.git "$TLDUMP_REV" \
    && git checkout -q FETCH_HEAD && rm -rf .git
COPY requirements.txt /tmp/
RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt

FROM ubuntu:24.04
LABEL app=tfclient
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates python3 libmbedtls14t64 libmbedx509-1t64 libmbedcrypto7t64 \
      libcurl3t64-gnutls libplist-2.0-4 libzip4t64 zlib1g \
    && rm -rf /var/lib/apt/lists/*
COPY --from=python /opt/venv /opt/venv
COPY --from=python /opt/tldump /opt/tldump
COPY --from=unfairplay /out/unfairplay /usr/local/bin/
COPY --from=appleauth /src/build/apple-auth-testflight /usr/local/bin/
COPY --from=appleauth /src/python/apple_auth /opt/python/apple_auth
COPY --from=appleauth /opt/apple-auth/lib/ /usr/local/lib/
RUN ldconfig
WORKDIR /app
COPY tfclient tfclient
ENV PATH=/opt/venv/bin:/usr/local/bin:/usr/bin:/bin PYTHONPATH=/app:/opt/python \
    PYTHONUNBUFFERED=1 APPLE_AUTH_LIBRARY=/usr/local/lib/libapple_auth_client.so
CMD ["python", "-m", "tfclient"]
