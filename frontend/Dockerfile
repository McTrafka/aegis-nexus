# syntax=docker/dockerfile:1.7

# ---------- 1. deps ----------
FROM node:22-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json* ./
RUN if [ -f package-lock.json ]; then npm ci; else npm install; fi

# ---------- 2. test + build ----------
FROM node:22-alpine AS build
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .
ARG VITE_API_BASE=/api/v1
ENV VITE_API_BASE=${VITE_API_BASE}
RUN npm run test && npm run build

# ---------- 3. runtime ----------
# Статика раздаётся nginx; /api проксируется на backend, поэтому
# браузер видит один origin (cookie-сессия + CSRF работают без CORS).
FROM nginxinc/nginx-unprivileged:1.27-alpine AS runtime
COPY nginx.conf /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
ENV AEGIS_API_UPSTREAM=http://api:8000
EXPOSE 8080
CMD ["nginx", "-g", "daemon off;"]
