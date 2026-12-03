# syntax=docker/dockerfile:1.7

# --- build stage: type-check and bundle with the committed lockfile ---
# Debian rather than Alpine: TypeScript 7, rolldown, oxlint and Tailwind ship native
# binaries that are published for glibc first.
FROM node:24-slim AS build

WORKDIR /app

# Dependencies first, so source changes don't invalidate the install layer.
COPY package.json package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci

COPY . .
RUN npm run build

# --- runtime stage: static files behind nginx, running as a non-root user on port 8080 ---
FROM nginxinc/nginx-unprivileged:1.27-alpine AS runtime

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 8080

HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=5 \
    CMD wget -qO- http://127.0.0.1:8080/healthz >/dev/null || exit 1
