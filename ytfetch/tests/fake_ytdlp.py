"""Attrappe für yt-dlp in den Tests. Antwortet je nach Video-ID:

=============  ======================================================
okVideo0001    30 s, H.264 bis 720p; Abruf schreibt eine kleine Datei
ccVideo0001    wie oben, aber Creative Commons
privateVid1    „Private video“
botcheck001    „Sign in to confirm you’re not a bot“
ageLimit001    „Sign in to confirm your age“
longVideo01    Länge 99 999 s
liveVideo01    Live-Übertragung
noH264Vid01    nur VP9
slowVideo01    Abruf schläft 30 s (zum Abbrechen)
strangeErr1    unbekannte Fehlermeldung
filtered001    Angaben gut, Abruf überspringt das Video (Filter)
bigVideo001    Abruf schreibt 2 MiB
=============  ======================================================
"""
import json
import sys
import time
from pathlib import Path

args = sys.argv[1:]
url = args[args.index("--") + 1]
vid = url.rsplit("=", 1)[-1]


def fail(message: str) -> None:
    sys.stderr.write(f"ERROR: [youtube] {vid}: {message}\n")
    sys.exit(1)


ERRORS = {
    "privateVid1": "Private video. Sign in if you've been granted access to this video",
    "botcheck001": "Sign in to confirm you’re not a bot. Use --cookies-from-browser",
    "ageLimit001": "Sign in to confirm your age. This video may be inappropriate for some users.",
    "strangeErr1": "Something entirely new happened",
}
if vid in ERRORS:
    fail(ERRORS[vid])

formats = [
    {"format_id": "136", "vcodec": "avc1.4d401f", "height": 720},
    {"format_id": "135", "vcodec": "avc1.4d401e", "height": 480},
    {"format_id": "140", "vcodec": "none", "acodec": "mp4a.40.2"},
]
if vid == "noH264Vid01":
    formats = [{"format_id": "247", "vcodec": "vp9", "height": 720}]
info = {
    "id": vid, "duration": 99999 if vid == "longVideo01" else 30,
    "is_live": vid == "liveVideo01", "formats": formats, "age_limit": 0,
    "license": "Creative Commons Attribution license (reuse allowed)" if vid == "ccVideo0001" else None,
}

if "--dump-single-json" in args:
    print(json.dumps(info))
    sys.exit(0)

home = next(a.split(":", 1)[1] for a in args if a.startswith("home:"))
template = args[args.index("-o") + 1]
job = template.split(".")[0]
if vid == "slowVideo01":
    time.sleep(30)
if vid == "filtered001":
    print(f"[download] {vid} does not pass filter (!is_live & duration <= 10), skipping ..")
    sys.exit(0)
for done in (0, 500, 1000):  # erst das Bild …
    print(f"HSP {done} 1000 NA", flush=True)
for done in (0, 200):  # … dann der Ton
    print(f"HSP {done} 200 NA", flush=True)
Path(home, f"{job}.mp4").write_bytes(b"\x00" * (2 * 1024 * 1024 if vid == "bigVideo001" else 1200))
