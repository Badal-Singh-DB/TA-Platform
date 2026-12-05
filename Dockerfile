FROM node:22-bookworm-slim AS frontend
WORKDIR /app
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/index.html frontend/vite.config.js ./
COPY frontend/src ./src
RUN npm run build

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TA_DEMO=false TA_SECURE_COOKIES=true
WORKDIR /app
COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt && useradd --system --uid 10001 talent \
    && install -d -o talent /var/lib/talent
COPY backend ./backend
COPY --from=frontend /app/dist ./frontend/dist
USER talent
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "backend.app.ta:app", "--host", "0.0.0.0", "--port", "8000"]

