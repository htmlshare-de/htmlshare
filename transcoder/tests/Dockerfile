# Test-Image für den Umwandlungsdienst. Baut auf dem fertigen Dienst-Image
# auf und bringt ein volles Debian-ffmpeg mit — nur, um Beispielvideos zu
# erzeugen und Ergebnisse zu prüfen. Der Dienst selbst nutzt weiter das
# eigene, schmale ffmpeg unter /usr/local/bin.
#
#   docker build -t htmlshare-transcoder:dev transcoder
#   docker build -t htmlshare-transcoder-test:dev -f transcoder/tests/Dockerfile transcoder
#   docker run --rm --read-only --tmpfs /tmp:size=512m --cap-drop ALL \
#       htmlshare-transcoder-test:dev
ARG BASE=htmlshare-transcoder:dev
FROM ${BASE}

USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
COPY tests/ ./tests/
USER transcoder

ENV SAMPLE_FFMPEG=/usr/bin/ffmpeg \
    SAMPLE_FFPROBE=/usr/bin/ffprobe

CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"]
