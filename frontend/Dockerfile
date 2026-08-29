# syntax=docker/dockerfile:1
FROM node:22-alpine

WORKDIR /app
COPY package.json package-lock.json* ./
RUN npm install

COPY . .

# node:alpine ships a `node` user at UID 1000, which matches the host user this
# runs as in development. Without this the anonymous node_modules volume stays
# root-owned and Vite cannot write its dependency cache.
RUN chown -R node:node /app
USER node

EXPOSE 5173
CMD ["npm", "run", "dev"]
