# Umwandlungsdienst — siehe docs/adr/0013-video-umwandlung.md.
#
# ffmpeg wird hier selbst gebaut, nur mit dem, was der Dienst braucht
# (ADR 0013): MOV/MP4 lesen, die erlaubten Decoder,
# libx264 und AAC schreiben, zscale/tonemap für HDR, MP4 ausgeben.
# Das hält das Image klein (das Debian-Paket brachte 842 MB mit LLVM und
# Mesa) und lässt in der Binärdatei nichts, was fremde Dateien anders
# lesen könnte.
#
# Neue ffmpeg-Version: FFMPEG_VERSION und FFMPEG_SHA256 zusammen ändern,
# dann die Tests laufen lassen (docs/adr/0013, Abschnitt „Pflege“).

ARG FFMPEG_VERSION=9.0.3
ARG FFMPEG_SHA256=ca9648b3add91f598ae8fecdddc18d8e58adc210efff22fd14a3ed39664aa7da

# --- Bau -----------------------------------------------------------------------
FROM debian:trixie-slim AS build
ARG FFMPEG_VERSION
ARG FFMPEG_SHA256

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential ca-certificates curl nasm pkg-config xz-utils \
        libx264-dev libzimg-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
RUN curl -fsSL -o ffmpeg.tar.xz "https://ffmpeg.org/releases/ffmpeg-${FFMPEG_VERSION}.tar.xz" \
    && echo "${FFMPEG_SHA256}  ffmpeg.tar.xz" | sha256sum -c - \
    && tar -xJf ffmpeg.tar.xz --strip-components=1 \
    && rm ffmpeg.tar.xz

# Filter: scale/zscale/tonemap/fps/format aus build_command, transpose/hflip/
# vflip für das automatische Drehen, aformat/aresample für Stereo-Ton, dazu
# die Grundbausteine des Filtergraphen.
RUN ./configure \
        --prefix=/opt/ffmpeg \
        --enable-gpl \
        --disable-everything --disable-autodetect \
        --disable-doc --disable-ffplay --disable-network --disable-debug \
        --disable-avdevice \
        --enable-libx264 --enable-libzimg \
        --enable-protocol=file,pipe \
        --enable-demuxer=mov \
        --enable-muxer=mp4 \
        --enable-decoder=h264,hevc,mpeg4,aac,alac,mp3float,pcm_s16le,pcm_s24le \
        --enable-parser=h264,hevc,mpeg4video,aac,mpegaudio \
        --enable-encoder=libx264,aac \
        --enable-filter=scale,zscale,tonemap,fps,format,transpose,hflip,vflip,aformat,aresample,null,anull,buffer,buffersink,abuffer,abuffersink \
    && make -j"$(nproc)" \
    && make install \
    && /opt/ffmpeg/bin/ffmpeg -hide_banner -version | head -1

# --- Laufzeit -----------------------------------------------------------------
FROM python:3.12-slim-trixie

RUN apt-get update \
    && apt-get install -y --no-install-recommends libx264-164 libzimg2 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=build /opt/ffmpeg/bin/ffmpeg /opt/ffmpeg/bin/ffprobe /usr/local/bin/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    FFMPEG=/usr/local/bin/ffmpeg \
    FFPROBE=/usr/local/bin/ffprobe

WORKDIR /srv/transcoder

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py ./

# Kein Root-Prozess. Gleiche UID wie der Benutzer ``app`` im
# App-Image (``useradd --system`` → 999), weil beide in ``video-out``
# schreiben.
ARG TRANSCODER_UID=999
RUN groupadd --system --gid ${TRANSCODER_UID} transcoder \
    && useradd --system --uid ${TRANSCODER_UID} --gid transcoder --no-create-home transcoder \
    # Beide Verzeichnisse gehören dem Dienstbenutzer: Wer ein leeres Volume
    # zuerst einhängt, gibt ihm den Besitzer. /in hängt im Compose nur lesend.
    && mkdir -p /in /out && chown transcoder:transcoder /in /out
USER transcoder

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
