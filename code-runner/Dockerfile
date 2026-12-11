# Multi-language secure sandbox execution image for DebugArena
FROM alpine:3.20

# Install Python 3, Node.js, and shadow for unprivileged user management
RUN apk add --no-cache \
    python3 \
    nodejs \
    shadow \
    && rm -rf /var/cache/apk/*

# Create unprivileged sandbox user (UID 1001, GID 1001)
RUN groupadd -g 1001 sandbox && \
    useradd -u 1001 -g sandbox -m -s /bin/sh sandbox

# Set working directory to /sandbox
WORKDIR /sandbox

# Copy entrypoint execution harness
COPY entrypoint.py /usr/local/bin/entrypoint.py
RUN chmod 755 /usr/local/bin/entrypoint.py

# Switch to non-root sandbox user
USER sandbox

# By default, runs entrypoint.py waiting for JSON input on stdin
ENTRYPOINT ["python3", "/usr/local/bin/entrypoint.py"]
