"""Sammel-Import aller Modelle, damit Alembic die Metadata kennt."""
from .auth import (  # noqa: F401
    ApiToken,
    Group,
    GroupDeniedPermission,
    GroupSetting,
    RoleScope,
    SignupCode,
    SignupInvite,
    User,
    UserPermission,
    UserRecoveryCode,
    UserSession,
    UserToken,
    UserTotp,
)
from .content import (  # noqa: F401
    AccessLog,
    Folder,
    FolderShare,
    GithubLink,
    Link,
    LinkFolder,
    Page,
    PageShare,
    PageTag,
    PageVersion,
    ScormAttempt,
    ShareResponse,
    Tag,
    Transfer,
    TransferPackage,
    UserBackup,
)
from .oauth import (  # noqa: F401
    OAuthAuthorizationCode,
    OAuthClient,
    OAuthRefreshToken,
)
from .partner import PartnerApp, PartnerLink  # noqa: F401
from .system import (  # noqa: F401
    AppSetting,
    AppUpdate,
    AuditLog,
    MailUsage,
    ShareReport,
    ThrottleEvent,
    UsageAlert,
    UsageDaily,
    UsageHourly,
    VideoJob,
    VideoUploadLink,
)
