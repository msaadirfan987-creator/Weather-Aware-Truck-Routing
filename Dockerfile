# 1. Build the React app
FROM node:22-slim AS frontend
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# 2. Run Django, which also serves the built app
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 FRONTEND_DIST=/app/dist PORT=8000
WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./
COPY --from=frontend /app/dist /app/dist
RUN useradd --no-create-home app
USER app
EXPOSE 8000
# One process with threads: the work is waiting for APIs, and all threads share one cache.
CMD exec gunicorn config.wsgi --workers 1 --threads 16 --timeout 120 --bind 0.0.0.0:$PORT
