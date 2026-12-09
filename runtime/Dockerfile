FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8767 EDEN_DB_PATH=/var/data/eden.db
WORKDIR /app
COPY runtime/ /app/
RUN useradd --create-home --uid 10001 eden && mkdir -p /var/data && chown -R eden:eden /app /var/data
USER eden
EXPOSE 8767
CMD ["python","eden.py"]
