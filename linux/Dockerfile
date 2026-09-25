# The Linux build machine: Ubuntu 22.04, the oldest glibc Tulip 2 supports.
# Used by `make linux-appimage` (linux/build-in-docker.sh).
FROM ubuntu:22.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential pkg-config git python3 ca-certificates curl file \
    libsdl2-dev libasound2-dev libffi-dev libfreetype-dev \
 && rm -rf /var/lib/apt/lists/*
