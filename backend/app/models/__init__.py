"""SQLAlchemy models.

Importing this package registers every table on ``Base.metadata``, which is
what Alembic autogenerate reads.
"""

from app.models.base import (  # noqa: F401
    Base,
    BuyerTier,
    ContactAcquisition,
    DomainStatus,
    EmailStatus,
    JobStatus,
    OrgStatus,
    ProspectStatus,
    SourceKind,
    VerificationState,
)
from app.models.evidence import (  # noqa: F401
    Evidence,
    RawDocument,
    Signal,
    Source,
    SourceTrustHistory,
    Technology,
)
from app.models.ops import (  # noqa: F401
    BackupRecord,
    HostHealth,
    Job,
    MergeDecision,
    SystemMetric,
)
from app.models.organization import (  # noqa: F401
    Domain,
    Location,
    Organization,
    OrganizationIdentifier,
    OrganizationName,
    OrganizationRelationship,
)
from app.models.brief import (  # noqa: F401
    Brief,
    BriefRun,
    BriefRunStatus,
    BriefStatus,
    FieldStrictness,
    WantedField,
)
from app.models.auto_search import AutoSearch  # noqa: F401
from app.models.icp import IcpProfileRow  # noqa: F401
from app.models.prospect import Prospect  # noqa: F401
from app.models.review import PersonReview, ReviewDecision  # noqa: F401
from app.models.world import WorldCell, WorldSearch  # noqa: F401
from app.models.outreach import ContactEvent, Deal, EmailTemplate, WebSearch  # noqa: F401
from app.models.person import (  # noqa: F401
    DomainEmailProfile,
    Email,
    Person,
    SuppressionEntry,
)

__all__ = [
    "Base",
    "BuyerTier", "DomainStatus", "EmailStatus", "JobStatus", "OrgStatus",
    "SourceKind", "VerificationState",
    "Organization", "OrganizationName", "Domain", "OrganizationIdentifier",
    "Location", "OrganizationRelationship",
    "Person", "Email", "DomainEmailProfile", "SuppressionEntry",
    "Source", "SourceTrustHistory", "RawDocument", "Evidence", "Signal", "Technology",
    "Job", "HostHealth", "MergeDecision", "SystemMetric", "BackupRecord",
    "Prospect", "ProspectStatus", "ContactAcquisition",
    "Brief", "BriefRun", "BriefStatus", "BriefRunStatus",
    "WantedField", "FieldStrictness",
    "AutoSearch", "IcpProfileRow", "WorldCell", "WorldSearch",
    "PersonReview", "ReviewDecision",
    "ContactEvent", "Deal", "EmailTemplate", "WebSearch",
]
