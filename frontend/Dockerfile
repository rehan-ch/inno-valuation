# syntax=docker/dockerfile:1
# The website image (P8.04). Build from the frontend folder:
#
#   docker build -t innovaluation-web \
#     --build-arg NEXT_PUBLIC_API_BASE_URL=https://api.example.com frontend
#
# The API's address is part of the build: Next.js writes NEXT_PUBLIC_ values into the
# pages' scripts, and the content policy allows connections to that address only. So an
# image is built per environment (staging, live), not moved between them.

# ---- dependencies, exactly as locked ----
FROM node:22-bookworm-slim AS dependencies
WORKDIR /app
COPY package.json package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci

# ---- build ----
FROM node:22-bookworm-slim AS build
WORKDIR /app
ARG NEXT_PUBLIC_API_BASE_URL
RUN case "$NEXT_PUBLIC_API_BASE_URL" in \
      http://*|https://*) ;; \
      *) echo "Set --build-arg NEXT_PUBLIC_API_BASE_URL to the API's address, for example https://api.example.com" >&2; exit 1 ;; \
    esac
ENV NEXT_PUBLIC_API_BASE_URL=$NEXT_PUBLIC_API_BASE_URL \
    NEXT_TELEMETRY_DISABLED=1
COPY --from=dependencies /app/node_modules node_modules
COPY . .
RUN npm run build

# ---- the image that runs: the standalone server and its files, nothing else ----
FROM node:22-bookworm-slim
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0
WORKDIR /app
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
COPY --from=build --chown=node:node /app/public ./public

# Never root.
USER node
EXPOSE 3000

# /health is a page of this site; it answers when the server can render.
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD node -e "fetch('http://127.0.0.1:' + process.env.PORT + '/health').then((r) => process.exit(r.ok ? 0 : 1)).catch(() => process.exit(1))"

CMD ["node", "server.js"]
