FROM python:3.13-alpine
# tzdata: without it TZ is ignored and "today" in the prompt is UTC
RUN apk add --no-cache tzdata
WORKDIR /app
COPY app.py .
RUN adduser -D -H app
USER app
ENV PYTHONUNBUFFERED=1
EXPOSE 8765
HEALTHCHECK --interval=60s --timeout=5s --start-period=20s \
  CMD wget -qO- http://127.0.0.1:8765/health >/dev/null || exit 1
CMD ["python", "app.py"]
