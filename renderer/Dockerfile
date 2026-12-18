# Vorschau-Renderer — siehe docs/adr/0004-vorschau-renderer.md.
# Das Image bringt Chromium samt Systembibliotheken und den Benutzer
# ``pwuser`` mit. Version muss zu ``playwright`` in requirements.txt passen.
FROM mcr.microsoft.com/playwright/python:v1.63.0-noble

WORKDIR /srv/renderer

# Ubuntu markiert das System-Python als „extern verwaltet“ — im Container
# gibt es nichts anderes, also direkt dorthin installieren.
ENV PIP_BREAK_SYSTEM_PACKAGES=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py netfilter.py ./
COPY tests/ ./tests/

# kein Root-Prozess. Das Wurzel-Dateisystem ist im Compose
# schreibgeschützt; Chromium schreibt nur nach /tmp (tmpfs).
USER pwuser

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
