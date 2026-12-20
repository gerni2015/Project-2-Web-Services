FROM node:24-slim AS build
WORKDIR /web
COPY package.json package-lock.json ./
# certs/: ver backend/Dockerfile y README.
RUN --mount=type=bind,source=certs,target=/certs \
    cat /dev/null $(find /certs -name '*.crt') > /tmp/ca.pem \
    && NODE_EXTRA_CA_CERTS=/tmp/ca.pem npm ci --no-audit --no-fund \
    && rm /tmp/ca.pem
COPY . .
RUN npm run build

FROM nginx:1.29-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /web/dist /usr/share/nginx/html
