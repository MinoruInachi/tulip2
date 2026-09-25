# The Windows build machine: MinGW-w64 on Ubuntu, cross-compiling a
# 64-bit Windows program. Used by `make windows-zip` (windows/build-in-docker.sh).
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential pkg-config git python3 ca-certificates curl zip \
    libfreetype-dev mingw-w64 \
 && rm -rf /var/lib/apt/lists/*
