"""Isolationstest Gruppen, Ebene A: Vollständigkeit.

Jede Route und jede Tabelle bekennt sich, wie sie zur Trennung der Gruppen
steht. Eine neue Route oder Tabelle ohne Eintrag lässt diesen Test scheitern,
ebenso ein Eintrag, den es nicht mehr gibt.

Routen (``"METHODE /pfad"``):

- ``SCOPED``  — die Gruppe grenzt ein (``services/groups``: ``scope``,
  ``ensure_visible``, ``same_group`` über ``deps.can_see_others``,
  ``recipient_clauses``).
- ``GLOBAL``  — bewusst instanzweit (ADR 0010 Punkt 2), für alle gleich oder
  nur Superadmins.
- ``PUBLIC``  — ohne Anmeldung erreichbar; Zugang über Kürzel, Token, Code
  oder gar nicht.
- ``OWN``     — nur Daten des eigenen Kontos (Besitzprüfung ``user_id``);
  die Gruppe spielt keine Rolle, weil schon das Konto trennt.

Die Admin-API (``/api/v1/admin``) ist schon in ``test_groups.py``
(``SCOPED``/``GLOBAL``, nach Pfad) eingeordnet; hier wird sie von dort
übernommen, damit es nur eine Liste gibt.

Tabellen:

- ``GROUP``    — eigene Spalte ``group_id`` → ``groups``.
- ``OWNER``    — eine Spalte zeigt direkt auf ``users`` (meist ``user_id``).
- ``VIA``      — hängt über ein Elternobjekt am Konto oder an der Gruppe.
- ``INSTANCE`` — instanzweit, gehört keinem Konto und keiner Gruppe.

Ob eine Einstufung **stimmt**, prüft Ebene B (``test_isolation_*.py``).
Einträge mit ``# prüfen:`` sind beim Lesen des Codes fraglich geblieben.
"""
from __future__ import annotations

from app.tests.test_groups import GLOBAL as ADMIN_GLOBAL
from app.tests.test_groups import SCOPED as ADMIN_SCOPED

SCOPED = "eingegrenzt"
GLOBAL = "bewusst global"
PUBLIC = "öffentlich"
OWN = "nur eigenes Konto"

ADMIN_PREFIX = "/api/v1/admin"
# In test_groups.py ausgenommen: Updates sind System und nur für Superadmins.
ADMIN_UPDATES = "/api/v1/admin/updates"


# --- Routen außerhalb der Admin-API ------------------------------------------

ROUTES: dict[str, str] = {
    # Start, Anmeldung, Rechtliches, Gruppen-Einstieg (routers/web.py)
    "GET /": PUBLIC,
    "GET /anmelden": PUBLIC,
    "GET /anmelden/schule": PUBLIC,          # Liste der Gruppen mit listed_on_login
    "GET /g/{slug}": PUBLIC,                 # Einstieg einer Gruppe
    "GET /impressum": PUBLIC,
    "GET /datenschutz": PUBLIC,
    "GET /setup": PUBLIC,
    "GET /manifest.webmanifest": PUBLIC,
    "GET /branding/{filename}": PUBLIC,
    "GET /healthz": PUBLIC,
    "GET /readyz": PUBLIC,
    "MOUNT /static": PUBLIC,
    "GET /docs": PUBLIC,
    "GET /docs/oauth2-redirect": PUBLIC,
    "GET /redoc": PUBLIC,
    "GET /openapi.json": PUBLIC,
    "GET /sitemap.xml": PUBLIC,

    # Seiten für angemeldete Konten (routers/web.py)
    "GET /dashboard": OWN,
    "GET /einstellungen": OWN,
    "GET /freigaben": OWN,
    "GET /profil": OWN,
    "GET /postkorb": OWN,                    # prüfen: Empfängerliste kommt aus /api/v1/users/directory
    "GET /wissen": OWN,                      # Mein Wissen (ADR 0015), nur eigene Einträge
    "GET /wissen/vorschlaege": OWN,
    "GET /wissen/einfuegen": OWN,
    "GET /wissen/{entry_id}": OWN,
    "GET /ergebnisse/{share_id}": OWN,       # nur die Besitzerin, auch Admins nicht (ADR 0005)
    "GET /admin/bestaetigen": OWN,           # Bestätigung des eigenen zweiten Faktors

    # Admin-Seiten (routers/web.py); Daten wie die Admin-API darunter
    "GET /admin/users": SCOPED,
    "GET /admin": SCOPED,                    # Kacheln: Zahlen der eigenen Gruppe
    "GET /admin/audit": SCOPED,
    "GET /admin/einladungen": SCOPED,
    "GET /admin/einladungen/{invite_id}/druck": SCOPED,
    "GET /admin/gruppen": SCOPED,
    "GET /admin/meldungen": SCOPED,
    "GET /admin/statistik": SCOPED,
    "GET /admin/partner": SCOPED,            # prüfen: Partner-Apps global, Verknüpfungen je Gruppe
    "GET /admin/wartung": SCOPED,            # nur noch Weiterleitung
    "GET /admin/mitteilungen": SCOPED,       # Banner nur instanzweit, Rundmail je Gruppe
    "GET /admin/updates": GLOBAL,
    "GET /admin/settings": GLOBAL,
    "GET /admin/system": GLOBAL,
    "GET /admin/permissions": GLOBAL,
    "GET /admin/nutzungsbedingungen": GLOBAL,

    # Hilfe: für alle Gruppen gleich (routers/web.py, routers/help.py)
    "GET /hilfe": GLOBAL,
    # Mit „Mein Wissen einbeziehen“ stehen die eigenen Hausregeln darin (ADR 0015).
    "GET /hilfe/ki-prompt": OWN,
    "GET /hilfe/ki-prompt.txt": OWN,
    "GET /hilfe/neu": GLOBAL,
    "GET /hilfe/zu": GLOBAL,
    "GET /hilfe/themen": GLOBAL,
    "GET /hilfe/themen/{area}/{slug}": GLOBAL,
    "GET /hilfe/bilder/{area}/{name}": GLOBAL,
    "GET /hilfe/videos/{name}": GLOBAL,
    "GET /info/hilfe": PUBLIC,
    "GET /info/hilfe/{slug}": PUBLIC,
    "GET /info/hilfe/bilder/{name}": PUBLIC,
    "GET /info/video/{video}": PUBLIC,
    "GET /info/video/{video}/datei/{name}": PUBLIC,

    # Einrichtung (routers/setup.py): nur bis zum Abschluss offen
    "GET /api/v1/setup/status": PUBLIC,
    "POST /api/v1/setup/welcome": PUBLIC,
    "POST /api/v1/setup/admin": PUBLIC,
    "POST /api/v1/setup/branding": PUBLIC,
    "POST /api/v1/setup/mail": PUBLIC,
    "POST /api/v1/setup/mail/skip": PUBLIC,
    "POST /api/v1/setup/finish": PUBLIC,

    # Anmeldung, Einladung, Passwort (routers/auth.py, mfa.py, signup.py)
    "POST /api/v1/auth/login": PUBLIC,
    "POST /api/v1/auth/logout": PUBLIC,
    "POST /api/v1/auth/password-change": OWN,
    "POST /api/v1/auth/2fa/verify": OWN,
    "GET /auth/invite/{token}": PUBLIC,
    "POST /auth/invite/{token}": PUBLIC,
    "GET /auth/reset/{token}": PUBLIC,
    "POST /auth/reset/{token}": PUBLIC,
    "GET /auth/join": PUBLIC,
    "GET /auth/join/{code}": PUBLIC,         # Gruppe kommt aus der Einladung
    "POST /auth/join/{code}": PUBLIC,

    # IServ (routers/auth_iserv.py): Gruppe im verschlüsselten Flow-Cookie
    "GET /auth/iserv/start": PUBLIC,
    "GET /auth/iserv/callback": PUBLIC,
    "GET /auth/iserv/verknuepfen": PUBLIC,
    "POST /api/v1/auth/iserv/link-confirm": PUBLIC,

    # Abgelaufene Konten (routers/account_expired.py)
    "GET /konto-abgelaufen": OWN,
    "GET /api/v1/account-expired/backup": OWN,
    "POST /api/v1/account-expired/backup": OWN,
    "GET /api/v1/account-expired/backup/{backup_uuid}/download": OWN,

    # Eigenes Konto (routers/me.py, mfa.py)
    "GET /api/v1/me": OWN,
    "PUT /api/v1/me": OWN,
    "POST /api/v1/me/accept-terms": OWN,
    "POST /api/v1/me/reject-terms": OWN,
    "GET /api/v1/me/terms": OWN,
    "POST /api/v1/me/credentials": OWN,
    "POST /api/v1/me/dashboard-sort": OWN,
    "POST /api/v1/me/iserv/unlink": OWN,
    "POST /api/v1/me/notifications": OWN,
    "POST /api/v1/me/previews": OWN,
    "POST /api/v1/me/sidebar": OWN,
    "GET /api/v1/me/storage": OWN,
    "POST /api/v1/me/theme": OWN,
    "POST /api/v1/me/tour": OWN,
    "POST /api/v1/me/ui-mode": OWN,
    "POST /api/v1/me/versions/cleanup": OWN,
    "POST /api/v1/me/versions/cleanup-preview": OWN,
    "GET /api/v1/me/versions/summary": OWN,
    "GET /api/v1/me/2fa": OWN,
    "DELETE /api/v1/me/2fa": OWN,
    "POST /api/v1/me/2fa/setup": OWN,
    "POST /api/v1/me/2fa/confirm": OWN,
    "POST /api/v1/me/2fa/recovery-codes": OWN,

    # Video-Umwandlung (routers/video_jobs.py): Aufträge des eigenen Kontos
    "PUT /api/v1/video-jobs/upload": OWN,
    "GET /api/v1/video-jobs": OWN,
    "GET /api/v1/video-jobs/{job_uuid}": OWN,
    "POST /api/v1/video-jobs/{job_uuid}/start": OWN,
    "POST /api/v1/video-jobs/{job_uuid}/cancel": OWN,
    "POST /api/v1/video-jobs/{job_uuid}/retry": OWN,
    "POST /api/v1/video-jobs/{job_uuid}/seen": OWN,
    # YouTube-Seiten: Anlegen und Ausschnitt nur am eigenen Konto
    "POST /api/v1/youtube/preview": OWN,
    "POST /api/v1/youtube": OWN,
    "PUT /api/v1/youtube/{page_id}": OWN,
    # Offline-Kopie (ADR 0014): nur am eigenen Video
    "POST /api/v1/youtube/{page_id}/offline": OWN,
    "DELETE /api/v1/youtube/{page_id}/offline": OWN,

    # Sicherungen (routers/backups.py, backup_links.py)
    "GET /api/v1/me/backups": OWN,
    "POST /api/v1/me/backups": OWN,
    "GET /api/v1/me/backups/estimate": OWN,
    "POST /api/v1/me/backups/import": OWN,
    "GET /api/v1/me/backups/import/{backup_uuid}/preview": OWN,
    "GET /api/v1/me/backups/import/{backup_uuid}/links.csv": OWN,
    "POST /api/v1/me/backups/import/{backup_uuid}/apply": OWN,
    "GET /api/v1/me/backups/{backup_uuid}/download": OWN,
    "DELETE /api/v1/me/backups/{backup_uuid}": OWN,
    "GET /b/{token}": PUBLIC,                # Download-Link aus der Mail

    # Seiten (routers/pages.py): Besitzerin oder Admin mit admin.content_others
    # in derselben Gruppe, nur im Browser (deps.can_see_others)
    "GET /api/v1/pages": OWN,
    "POST /api/v1/pages": OWN,
    "POST /api/v1/pages/embedded-videos": OWN,
    "GET /api/v1/pages/preview-status": OWN,
    "POST /api/v1/pages/relink": OWN,
    "GET /api/v1/pages/{page_id}": SCOPED,
    "PUT /api/v1/pages/{page_id}": SCOPED,
    "DELETE /api/v1/pages/{page_id}": SCOPED,
    "POST /api/v1/pages/{page_id}/restore": SCOPED,
    "POST /api/v1/pages/{page_id}/upload": SCOPED,
    "GET /api/v1/pages/{page_id}/versions": SCOPED,
    "GET /api/v1/pages/{page_id}/versions/{version}/privacy": SCOPED,
    "POST /api/v1/pages/{page_id}/rollback": SCOPED,
    "GET /api/v1/pages/{page_id}/stats": SCOPED,
    "GET /api/v1/pages/{page_id}/cover": SCOPED,
    "POST /api/v1/pages/{page_id}/cover": SCOPED,
    "DELETE /api/v1/pages/{page_id}/cover": SCOPED,
    "PUT /api/v1/pages/{page_id}/tags": SCOPED,
    "GET /api/v1/pages/{page_id}/preview": SCOPED,
    "GET /api/v1/pages/{page_id}/github": SCOPED,
    "POST /api/v1/pages/{page_id}/github": SCOPED,
    "DELETE /api/v1/pages/{page_id}/github": SCOPED,
    "POST /api/v1/pages/{page_id}/github/sync": SCOPED,
    "GET /api/v1/pages/{page_id}/export": OWN,

    # Freigaben (routers/page_shares.py, folder_shares.py): wie Seiten
    "GET /api/v1/pages/{page_id}/shares": SCOPED,
    "POST /api/v1/pages/{page_id}/shares": SCOPED,
    "GET /api/v1/page-shares/{share_id}": SCOPED,
    "PUT /api/v1/page-shares/{share_id}": SCOPED,
    "DELETE /api/v1/page-shares/{share_id}": SCOPED,
    "GET /api/v1/page-shares/{share_id}/embed": SCOPED,
    "GET /api/v1/page-shares/{share_id}/qr": SCOPED,
    "GET /api/v1/page-shares/{share_id}/stats": SCOPED,
    "GET /api/v1/folders/{folder_id}/shares": SCOPED,
    "POST /api/v1/folders/{folder_id}/shares": SCOPED,
    "GET /api/v1/folder-shares/{share_id}": SCOPED,
    "PUT /api/v1/folder-shares/{share_id}": SCOPED,
    "DELETE /api/v1/folder-shares/{share_id}": SCOPED,
    "GET /api/v1/folder-shares/{share_id}/embed": SCOPED,
    "GET /api/v1/folder-shares/{share_id}/qr": SCOPED,

    # Eingaben der Lernenden (routers/responses.py): nur die Besitzerin
    "GET /api/v1/page-shares/{share_id}/responses": OWN,
    "DELETE /api/v1/page-shares/{share_id}/responses": OWN,
    "GET /api/v1/page-shares/{share_id}/responses/export": OWN,
    "GET /api/v1/page-shares/{share_id}/responses/{response_id}": OWN,
    "DELETE /api/v1/page-shares/{share_id}/responses/{response_id}": OWN,
    "POST /api/v1/page-shares/{share_id}/responses/{response_id}/view": OWN,

    # Ordner, Tags, Links (routers/folders.py, tags.py, links.py)
    "GET /api/v1/folders": OWN,
    "POST /api/v1/folders": OWN,
    "PUT /api/v1/folders/{fid}": OWN,
    "DELETE /api/v1/folders/{fid}": OWN,
    "GET /api/v1/folders/{fid}/breadcrumb": OWN,
    "GET /api/v1/folders/{fid}/stats": OWN,
    "GET /api/v1/folders/{fid}/tree-preview": OWN,
    "GET /api/v1/folders/{fid}/export": OWN,
    "GET /api/v1/tags": OWN,
    "POST /api/v1/tags": OWN,
    "DELETE /api/v1/tags/{tid}": OWN,
    "GET /api/v1/link-folders": OWN,
    "POST /api/v1/link-folders": OWN,
    "PUT /api/v1/link-folders/{fid}": OWN,
    "DELETE /api/v1/link-folders/{fid}": OWN,
    "POST /api/v1/link-folders/{fid}/restore": OWN,
    "GET /api/v1/links": OWN,
    "POST /api/v1/links": OWN,
    "POST /api/v1/links/bulk": OWN,
    "POST /api/v1/links/move": OWN,
    "POST /api/v1/links/reorder": OWN,
    "GET /api/v1/links/preview-status": OWN,
    "GET /api/v1/links/usage": OWN,
    "GET /api/v1/links/{lid}": OWN,
    "PUT /api/v1/links/{lid}": OWN,
    "DELETE /api/v1/links/{lid}": OWN,
    "POST /api/v1/links/{lid}/restore": OWN,
    "POST /api/v1/links/{lid}/refresh": OWN,
    "GET /api/v1/links/{lid}/image": OWN,
    "POST /api/v1/links/{lid}/image": OWN,
    "DELETE /api/v1/links/{lid}/image": OWN,
    # Mein Wissen (routers/knowledge.py, ADR 0015)
    "GET /api/v1/knowledge": OWN,
    "POST /api/v1/knowledge": OWN,
    "GET /api/v1/knowledge/{entry_id}": OWN,
    "PUT /api/v1/knowledge/{entry_id}": OWN,
    "DELETE /api/v1/knowledge/{entry_id}": OWN,
    "GET /api/v1/knowledge/{entry_id}/versions": OWN,
    "GET /api/v1/knowledge/{entry_id}/versions/{version}": OWN,
    "POST /api/v1/knowledge/{entry_id}/rollback": OWN,
    "POST /api/v1/knowledge/import-block": OWN,
    "GET /api/v1/knowledge/export": OWN,
    # Kopie einer eigenen Seite als Vorlage; fremde Seiten → 404.
    "POST /api/v1/pages/{page_id}/as-template": OWN,
    "POST /api/v1/knowledge/{entry_id}/accept": OWN,
    "POST /api/v1/knowledge/{entry_id}/reject": OWN,

    # Export/Import, Rückmeldung (routers/exports.py, imports.py, feedback.py)
    "POST /api/v1/exports": OWN,
    "POST /api/v1/imports/zip": OWN,
    "POST /api/v1/feedback": OWN,

    # Postkorb (routers/transfers.py): Empfänger nur aus der eigenen Gruppe
    "GET /api/v1/users/directory": SCOPED,
    "POST /api/v1/transfers": SCOPED,
    "GET /api/v1/transfers/inbox": OWN,
    "GET /api/v1/transfers/inbox/count": OWN,
    "GET /api/v1/transfers/sent": OWN,
    "GET /api/v1/transfers/{transfer_id}/manifest": OWN,
    "POST /api/v1/transfers/{transfer_id}/accept": OWN,
    "POST /api/v1/transfers/{transfer_id}/decline": OWN,
    "POST /api/v1/transfers/{transfer_id}/withdraw": OWN,

    # API-Tokens, Rechte (routers/api_tokens.py, role_scopes.py)
    "GET /api/v1/api-tokens": OWN,
    "POST /api/v1/api-tokens": OWN,
    "GET /api/v1/api-tokens/defaults": OWN,
    "POST /api/v1/api-tokens/{tid}/revoke": OWN,
    "GET /api/v1/scopes": GLOBAL,
    "GET /api/v1/permissions/catalog": GLOBAL,
    "GET /api/v1/permissions/matrix": GLOBAL,
    "PUT /api/v1/permissions/matrix": GLOBAL,
    "PUT /api/v1/permissions/limits": GLOBAL,
    "GET /api/v1/permissions/ui": GLOBAL,
    "PUT /api/v1/permissions/ui": GLOBAL,
    "DELETE /api/v1/permissions/orphans/{key}": GLOBAL,

    # MCP und OAuth (routers/mcp.py, oauth.py): Bearer-Token des Kontos
    "GET /api/v1/mcp": OWN,
    "POST /api/v1/mcp": OWN,
    "DELETE /api/v1/mcp": OWN,
    "GET /.well-known/oauth-authorization-server": PUBLIC,
    "GET /.well-known/oauth-protected-resource": PUBLIC,
    "GET /.well-known/oauth-protected-resource/api/v1/mcp": PUBLIC,
    "POST /oauth/register": PUBLIC,          # prüfen: Clients sind instanzweit (oauth_clients)
    "GET /oauth/authorize": PUBLIC,
    "POST /oauth/authorize": OWN,
    "POST /oauth/token": PUBLIC,
    "POST /oauth/revoke": PUBLIC,
    "GET /api/v1/oauth/connections": OWN,
    "POST /api/v1/oauth/connections/{grant_id}/revoke": OWN,

    # Partner-Apps (routers/partner.py): App-Token, verknüpftes Konto
    "GET /api/v1/partner/whoami": OWN,
    "GET /api/v1/partner/limits": OWN,
    "POST /api/v1/partner/links": OWN,       # prüfen: Anfrage an ein Konto, Admin der Gruppe bestätigt
    "GET /api/v1/partner/links/{ref}": OWN,
    "DELETE /api/v1/partner/links/{ref}": OWN,
    "POST /api/v1/partner/pages": OWN,
    "POST /api/v1/partner/pages/{page_id}/versions": OWN,
    "GET /api/v1/me/partner-links": OWN,
    "POST /api/v1/me/partner-links/{link_id}/disconnect": OWN,

    # Öffentliche Auslieferung (routers/public_pages.py, responses_public.py)
    "GET /p/{slug}": PUBLIC,
    "GET /p/{slug}/{subpath:path}": PUBLIC,
    "POST /p/{slug}/unlock": PUBLIC,
    "POST /p/{slug}/_hs/join": PUBLIC,
    "GET /p/{slug}/_hs/state": PUBLIC,
    "PUT /p/{slug}/_hs/state": PUBLIC,
    "POST /p/{slug}/_hs/submit": PUBLIC,
    "GET /p/{slug}/_hs/scorm": PUBLIC,
    "GET /p/{slug}/_hs/scorm/{sco_key}": PUBLIC,
    "PUT /p/{slug}/_hs/scorm/{sco_key}": PUBLIC,
    "GET /f/{slug}": PUBLIC,
    "POST /f/{slug}/unlock": PUBLIC,
    "GET /pv/{token}": PUBLIC,               # signierte Vorschau
    "GET /pv/{token}/{subpath:path}": PUBLIC,
    "GET /rv/{token}": PUBLIC,               # signierte Ansicht einer Eingabe
    "GET /rv/{token}/{subpath:path}": PUBLIC,
    "GET /rv/{token}/_hs/state": PUBLIC,
    # Vorschau für Angemeldete: Besitzerin oder Admin der Gruppe (can_see_others)
    "GET /preview/p/{page_id}": SCOPED,
    "GET /preview/p/{page_id}/{subpath:path}": SCOPED,
    "GET /preview/f/{folder_id}": SCOPED,

    # Sonstiges
    "GET /melden": PUBLIC,
    "POST /melden": PUBLIC,
    "GET /vu/{token}": PUBLIC,               # Video-Upload-Link
    "POST /vu/{token}": PUBLIC,
    "PUT /vu/{token}": PUBLIC,               # dasselbe als Datenstrom
    "GET /vu/{token}/status": PUBLIC,        # Stand des eigenen Auftrags, Token = Nachweis
    "POST /webhooks/github": PUBLIC,         # signiert (HMAC)
}


# --- Tabellen -----------------------------------------------------------------

GROUP = "GROUP"
OWNER = "OWNER"
VIA = "VIA"
INSTANCE = "INSTANCE"

# Tabelle → (Klasse, Spalte, Ziel). Ziel ist bei GROUP ``groups``, bei OWNER
# ``users``, bei VIA die Eltern-Tabelle; INSTANCE hat keine Spalte.
MODELS: dict[str, tuple[str, str | None, str | None]] = {
    # eigene group_id
    "users": (GROUP, "group_id", "groups"),
    "audit_log": (GROUP, "group_id", "groups"),
    "signup_invites": (GROUP, "group_id", "groups"),
    "group_denied_permissions": (GROUP, "group_id", "groups"),
    "group_settings": (GROUP, "group_id", "groups"),
    "mail_usage": (GROUP, "group_id", "groups"),
    "share_reports": (GROUP, "group_id", "groups"),
    "throttle_events": (GROUP, "group_id", "groups"),
    "usage_daily": (GROUP, "group_id", "groups"),   # Statistik, dazu user_id und page_id
    "usage_hourly": (GROUP, "group_id", "groups"),
    # direkt am Konto
    "pages": (OWNER, "user_id", "users"),
    "folders": (OWNER, "user_id", "users"),
    "page_shares": (OWNER, "user_id", "users"),
    "folder_shares": (OWNER, "user_id", "users"),
    "tags": (OWNER, "user_id", "users"),
    "links": (OWNER, "user_id", "users"),
    "link_folders": (OWNER, "user_id", "users"),
    # Wissensspeicher (ADR 0015): je Konto, Fassungen hängen am Eintrag.
    "knowledge_entries": (OWNER, "user_id", "users"),
    "knowledge_versions": (VIA, "entry_id", "knowledge_entries"),
    "api_tokens": (OWNER, "user_id", "users"),
    "oauth_authorization_codes": (OWNER, "user_id", "users"),
    "partner_links": (OWNER, "user_id", "users"),
    "sessions": (OWNER, "user_id", "users"),
    "user_backups": (OWNER, "user_id", "users"),
    "user_permissions": (OWNER, "user_id", "users"),
    "user_recovery_codes": (OWNER, "user_id", "users"),
    "user_tokens": (OWNER, "user_id", "users"),
    "user_totp": (OWNER, "user_id", "users"),
    "video_upload_links": (OWNER, "user_id", "users"),
    "video_jobs": (OWNER, "user_id", "users"),  # group_id nur zur Mail-Grenze, ohne FK
    "transfer_packages": (OWNER, "sender_id", "users"),
    "transfers": (OWNER, "sender_id", "users"),  # und recipient_id → users
    # über ein Elternobjekt
    "page_versions": (VIA, "page_id", "pages"),
    "page_tags": (VIA, "page_id", "pages"),
    "github_links": (VIA, "page_id", "pages"),
    "access_log": (VIA, "page_id", "pages"),
    "share_responses": (VIA, "share_id", "page_shares"),
    "scorm_attempts": (VIA, "response_id", "share_responses"),
    "signup_codes": (VIA, "invite_id", "signup_invites"),
    "oauth_refresh_tokens": (VIA, "api_token_id", "api_tokens"),
    # instanzweit
    "groups": (INSTANCE, None, None),
    "app_settings": (INSTANCE, None, None),
    "app_updates": (INSTANCE, None, None),
    "usage_alerts": (INSTANCE, None, None),          # nur intern: welche Warnung schon raus ist
    "role_scopes": (INSTANCE, None, None),           # Rechte-Matrix
    "partner_apps": (INSTANCE, None, None),          # Zuordnung je Konto: partner_links
    "oauth_clients": (INSTANCE, None, None),         # prüfen: Dynamic Client Registration für alle Gruppen
}


# --- Helfer -------------------------------------------------------------------


def _route_keys() -> set[str]:
    from app.main import app

    keys: set[str] = set()
    for route in app.routes:
        path = getattr(route, "path", None)
        if path is None:
            continue
        methods = getattr(route, "methods", None)
        if methods:
            keys |= {f"{m} {path}" for m in methods - {"HEAD"}}
        else:
            keys.add(f"MOUNT {path}")
    return keys


def _admin_class(path: str) -> str | None:
    if path.startswith(ADMIN_UPDATES):
        return GLOBAL
    if path in ADMIN_SCOPED:
        return SCOPED
    if path in ADMIN_GLOBAL:
        return GLOBAL
    return None


def classify(key: str) -> str | None:
    """Klasse einer Route ``"METHODE /pfad"``; ``None`` = nicht eingeordnet."""
    path = key.split(" ", 1)[1]
    if path.startswith(ADMIN_PREFIX):
        return _admin_class(path)
    return ROUTES.get(key)


# --- Routen -------------------------------------------------------------------


def test_every_route_is_classified():
    """Wer eine Route ergänzt, entscheidet hier, wie sie zu den Gruppen steht.

    Admin-Routen trägt man in ``test_groups.py`` ein (``SCOPED``/``GLOBAL``),
    alle anderen in ``ROUTES`` oben.
    """
    keys = _route_keys()
    unclassified = sorted(k for k in keys if classify(k) is None)
    assert not unclassified, f"Nicht eingeordnet (Isolation): {unclassified}"
    stale = sorted(set(ROUTES) - keys)
    assert not stale, f"In ROUTES, aber nicht mehr vorhanden: {stale}"
    assert set(ROUTES.values()) <= {SCOPED, GLOBAL, PUBLIC, OWN}


def test_admin_api_is_not_listed_twice():
    """Die Admin-API steht nur in ``test_groups.py``, nicht auch hier."""
    doubled = sorted(k for k in ROUTES if k.split(" ", 1)[1].startswith(ADMIN_PREFIX))
    assert not doubled, doubled


def test_admin_pages_need_a_login():
    """Eine Admin-Seite ist nie öffentlich."""
    wrong = sorted(
        k for k, cls in ROUTES.items() if k.split(" ", 1)[1].startswith("/admin/") and cls == PUBLIC
    )
    assert not wrong, wrong


# --- Tabellen -----------------------------------------------------------------


def _tables():
    import app.models  # noqa: F401 — registriert alle Modelle
    from app.db import Base

    return Base.metadata.tables


def test_every_table_is_classified():
    tables = _tables()
    unclassified = sorted(set(tables) - set(MODELS))
    assert not unclassified, f"Tabelle ohne Einstufung (Isolation): {unclassified}"
    stale = sorted(set(MODELS) - set(tables))
    assert not stale, f"In MODELS, aber keine Tabelle mehr: {stale}"


def test_declared_links_exist_as_foreign_keys():
    """Die angegebene Spalte gibt es und sie zeigt auf die angegebene Tabelle.

    Ein Umbau, der die Kette Inhalt → Konto → Gruppe zerreißt, fällt hier auf.
    """
    tables = _tables()
    problems = []
    for name, (cls, column, target) in MODELS.items():
        table = tables[name]
        if cls == INSTANCE:
            continue
        if column not in table.c:
            problems.append(f"{name}.{column} fehlt")
            continue
        targets = {fk.column.table.name for fk in table.c[column].foreign_keys}
        if target not in targets:
            problems.append(f"{name}.{column} zeigt auf {sorted(targets)}, erwartet {target}")
    assert not problems, problems


def test_via_chains_end_at_an_account_or_a_group():
    """Jede ``VIA``-Kette endet bei ``OWNER`` oder ``GROUP``, ohne Kreis."""
    for name, (cls, _, _) in MODELS.items():
        seen = [name]
        while cls == VIA:
            parent = MODELS[seen[-1]][2]
            assert parent in MODELS, f"{seen}: {parent} ohne Einstufung"
            assert parent not in seen, f"Kreis: {seen + [parent]}"
            seen.append(parent)
            cls = MODELS[parent][0]
        assert cls in {OWNER, GROUP, INSTANCE}, seen
        if len(seen) > 1:
            assert cls in {OWNER, GROUP}, f"{seen} endet instanzweit"


def test_instance_tables_carry_no_account_or_group():
    """Eine instanzweite Tabelle mit ``user_id`` oder ``group_id`` ist falsch eingeordnet."""
    tables = _tables()
    wrong = sorted(
        name
        for name, (cls, _, _) in MODELS.items()
        if cls == INSTANCE and ({"user_id", "group_id"} & set(tables[name].c.keys()))
    )
    assert not wrong, wrong
