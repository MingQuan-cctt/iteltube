FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    ca-certificates \
    curl \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir -U yt-dlp

WORKDIR /app
COPY itel_tube.py /app/itel_tube.py

ENV PORT=8080
EXPOSE 8080

CMD ["python", "itel_tube.py"]
