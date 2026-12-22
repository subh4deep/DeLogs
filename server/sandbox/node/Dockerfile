FROM node:22.12.0-alpine

RUN addgroup -g 10001 -S sandbox && \
    adduser -u 10001 -S -G sandbox -h /tmp -s /sbin/nologin sandbox && \
    mkdir -p /opt/runner /workspace && \
    chown 10001:10001 /workspace

WORKDIR /opt/runner
COPY package.json jest.config.cjs tsconfig.json runner.mjs /opt/runner/

RUN npm install --no-audit --no-fund --omit=dev && \
    chmod -R a+rX /opt/runner && \
    chmod 0444 /opt/runner/runner.mjs /opt/runner/jest.config.cjs /opt/runner/tsconfig.json

ENV HOME=/tmp \
    NODE_ENV=test

WORKDIR /workspace
USER 10001:10001

ENTRYPOINT ["node", "/opt/runner/runner.mjs"]
