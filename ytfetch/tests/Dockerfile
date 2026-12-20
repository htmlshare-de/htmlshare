# Test-Image für den Abrufdienst. Baut auf dem fertigen Dienst-Image auf und
# bringt ein volles Debian-ffmpeg mit — nur, um Beispieldateien zu erzeugen.
# Der Dienst selbst nutzt weiter das eigene ffmpeg ohne Decoder unter
# /usr/local/bin. YouTube wird in den Tests nie aufgerufen: eine Attrappe
# (tests/fake_ytdlp.py) spielt yt-dlp.
#
#   docker build -t htmlshare-ytfetch:dev ytfetch
#   docker build -t htmlshare-ytfetch-test:dev -f ytfetch/tests/Dockerfile ytfetch
#   docker run --rm --read-only --tmpfs /tmp:size=256m --cap-drop ALL --network none \
#       htmlshare-ytfetch-test:dev
ARG BASE=htmlshare-ytfetch:dev
FROM ${BASE}

USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
COPY tests/ ./tests/
USER ytfetch

ENV SAMPLE_FFMPEG=/usr/bin/ffmpeg

CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"]
