FROM python:3.13-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 pulseaudio pulseaudio-utils && rm -rf /var/lib/apt/lists/*
COPY hifjord.py remote.html /app/
ENV HIFJORD_HOME=/data PYTHONUNBUFFERED=1
VOLUME /data
ENTRYPOINT ["python", "/app/hifjord.py"]
