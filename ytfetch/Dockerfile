# Abrufdienst für die Offline-Kopie von YouTube-Videos — siehe
# docs/adr/0014-youtube-offline.md.
#
# ffmpeg wird hier selbst gebaut und kann nur umpacken: MOV/MP4 lesen,
# MP4 schreiben, ohne einen einzigen Decoder oder Encoder. yt-dlp braucht
# es nur, um Bild- und Tonspur ohne Neukodieren zusammenzufügen. Prüfen und
# Umwandeln macht danach der Transcoder (ohne Netz).
#
# Neue Versionen: FFMPEG_VERSION/FFMPEG_SHA256 und DENO_VERSION/DENO_SHA256
# jeweils zusammen ändern. yt-dlp steht in requirements.txt; der Wochenbau
# (.github/workflows/ytfetch-weekly.yml) setzt YTDLP_VERSION neu.

ARG FFMPEG_VERSION=9.0.3
ARG FFMPEG_SHA256=ca9648b3add91f598ae8fecdddc18d8e58adc210efff22fd14a3ed39664aa7da
ARG DENO_VERSION=2.9.9
ARG DENO_SHA256=96d071a7efe3104f3aab665ea4cfd7be8268a9b0e1ecdb4648b0108da91dd909

# --- ffmpeg (nur Umpacken) ---------------------------------------------------
FROM debian:trixie-slim AS ffmpeg
ARG FFMPEG_VERSION
ARG FFMPEG_SHA256

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential ca-certificates curl nasm pkg-config xz-utils \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
RUN curl -fsSL -o ffmpeg.tar.xz "https://ffmpeg.org/releases/ffmpeg-${FFMPEG_VERSION}.tar.xz" \
    && echo "${FFMPEG_SHA256}  ffmpeg.tar.xz" | sha256sum -c - \
    && tar -xJf ffmpeg.tar.xz --strip-components=1 \
    && rm ffmpeg.tar.xz

RUN ./configure \
        --prefix=/opt/ffmpeg \
        --disable-everything --disable-autodetect \
        --disable-doc --disable-ffplay --disable-network --disable-debug \
        --disable-avdevice \
        --enable-protocol=file,pipe \
        --enable-demuxer=mov \
        --enable-muxer=mp4 \
        --enable-parser=h264,aac \
        --enable-bsf=aac_adtstoasc,h264_mp4toannexb \
    && make -j"$(nproc)" \
    && make install \
    && /opt/ffmpeg/bin/ffmpeg -hide_banner -version | head -1

# --- Deno (JavaScript-Laufzeit für yt-dlp) -------------------------------------
FROM debian:trixie-slim AS deno
ARG DENO_VERSION
ARG DENO_SHA256

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl unzip \
    && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL -o deno.zip \
        "https://github.com/denoland/deno/releases/download/v${DENO_VERSION}/deno-x86_64-unknown-linux-gnu.zip" \
    && echo "${DENO_SHA256}  deno.zip" | sha256sum -c - \
    && unzip -q deno.zip -d /opt/deno \
    && /opt/deno/deno --version | head -1

# --- Laufzeit -----------------------------------------------------------------
FROM python:3.12-slim-trixie
ARG DENO_VERSION
ARG YTDLP_VERSION=

COPY --from=ffmpeg /opt/ffmpeg/bin/ffmpeg /opt/ffmpeg/bin/ffprobe /usr/local/bin/
COPY --from=deno /opt/deno/deno /usr/local/bin/deno

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    DENO_DIR=/tmp/deno \
    DENO_NO_UPDATE_CHECK=1 \
    FFMPEG_DIR=/usr/local/bin \
    DENO_VERSION=${DENO_VERSION}

WORKDIR /srv/ytfetch

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && if [ -n "${YTDLP_VERSION}" ]; then pip install --no-cache-dir "yt-dlp[default]==${YTDLP_VERSION}"; fi \
    && yt-dlp --version

COPY main.py ./

# Kein Root-Prozess. Gleiche UID wie ``app`` im App-Image (999), weil beide
# in ``video-in`` schreiben.
ARG YTFETCH_UID=999
RUN groupadd --system --gid ${YTFETCH_UID} ytfetch \
    && useradd --system --uid ${YTFETCH_UID} --gid ytfetch --no-create-home ytfetch \
    && mkdir -p /in && chown ytfetch:ytfetch /in
USER ytfetch

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
