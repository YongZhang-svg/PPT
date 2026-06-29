# ─────────────────────────────────────────────────────────────
# Frontend Build Stage
# ─────────────────────────────────────────────────────────────

# FROM node:20-alpine AS builder

# WORKDIR /app

# COPY package*.json ./
# RUN npm install

# COPY . .
# RUN npm run build

# ─────────────────────────────────────────────────────────────
# Nginx Serve Stage
# ─────────────────────────────────────────────────────────────

FROM ppt-master:frontend-vue

COPY ./dist /usr/share/nginx/html

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]
