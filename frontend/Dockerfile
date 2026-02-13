# Stage 1: Build React App
FROM node:18-alpine as build
WORKDIR /app
COPY package*.json ./
RUN npm install
COPY . .
RUN npm run build

# Stage 2: Serve with Nginx
FROM nginx:alpine
COPY --from=build /app/dist /usr/share/nginx/html
# Add custom nginx config for SPA routing if needed (skipping for now, default is ok for simple root)
EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
