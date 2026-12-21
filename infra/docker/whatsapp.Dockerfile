FROM node:22-alpine AS deps
WORKDIR /app
RUN apk add --no-cache git && git config --global url."https://github.com/".insteadOf "ssh://git@github.com/"
COPY whatsapp-service/package.json whatsapp-service/package-lock.json ./
RUN npm ci

FROM node:22-alpine AS builder
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY whatsapp-service/ ./
RUN npm run build

FROM node:22-alpine AS runner
WORKDIR /app
ENV NODE_ENV=production
RUN addgroup --system --gid 1001 nodejs && adduser --system --uid 1001 nodejs
COPY --from=builder --chown=nodejs:nodejs /app/package.json ./package.json
COPY --from=builder --chown=nodejs:nodejs /app/node_modules ./node_modules
COPY --from=builder --chown=nodejs:nodejs /app/dist ./dist
ENV HOST=0.0.0.0
RUN mkdir -p /data/whatsapp-session && chown -R nodejs:nodejs /data
USER nodejs
EXPOSE 3001
CMD ["node", "dist/index.js"]
