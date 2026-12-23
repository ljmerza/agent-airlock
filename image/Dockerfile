# The image an isolated session and its door run in. Built by `agent-airlock setup` from a copy of this folder.
# Claude Code is installed in the image: nothing of the host's own install, settings or sign-in goes in.
FROM ubuntu:24.04@sha256:73b999393d07f2bf65a40373778a44dc9a6d54ad7718d29247d8ff9413c4d6a8

ARG ISO_UID=1000
ARG ISO_GID=1000
ARG CLAUDE_VERSION=latest

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl git iptables ipset iproute2 python3 python3-pip \
      python3-venv procps less unzip xz-utils nodejs npm ripgrep util-linux \
 && rm -rf /var/lib/apt/lists/*

RUN npm install -g --no-fund --no-audit "@anthropic-ai/claude-code@${CLAUDE_VERSION}" \
 && npm cache clean --force \
 && claude --version

# The session's user has the host user's ids, so files it makes in the folder stay the owner's.
RUN if getent passwd "$ISO_UID" >/dev/null; then userdel -r "$(getent passwd "$ISO_UID" | cut -d: -f1)"; fi \
 && { getent group "$ISO_GID" >/dev/null || groupadd -g "$ISO_GID" iso; } \
 && useradd -u "$ISO_UID" -g "$ISO_GID" -M -d /iso-home -s /bin/bash iso

COPY entry.sh until.sh firewall.sh inside.py door.py fetch.py /iso-image/

# No setuid or setgid program anywhere; our own scripts root's alone.
RUN find / -xdev -perm /6000 -type f -exec chmod a-s {} + \
 && chown -R root:root /iso-image /usr/local && chmod -R go-w /iso-image /usr/local \
 && chmod -R a+rX /iso-image \
 && chmod 0755 /iso-image/entry.sh /iso-image/until.sh /iso-image/firewall.sh \
 && mkdir -p /iso-home /iso-in /iso-out
