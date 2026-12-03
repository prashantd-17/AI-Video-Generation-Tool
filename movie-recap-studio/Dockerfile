FROM node:22-bookworm-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    python3 \
    make \
    g++ \
    fonts-dejavu-core \
  && rm -rf /var/lib/apt/lists/*

RUN npm install -g pnpm@10

WORKDIR /app
COPY . .

RUN pnpm install --frozen-lockfile || pnpm install
RUN pnpm build

ENV NODE_ENV=production
ENV PORT=4100
ENV HOST=0.0.0.0
ENV STORAGE_DIR=/app/storage

VOLUME ["/app/storage"]
EXPOSE 4100

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD node scripts/healthcheck.mjs || exit 1

CMD ["node", "scripts/start-prod.mjs"]
