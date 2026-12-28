"""ICP profiles, stored so an operator can edit them without a deploy.

Scoring was always "configuration, not code" in intent (EDR-005), but the
configuration lived in a Python dataclass and an optional JSON file on disk --
neither editable from the running system. This table moves a profile's
definition into the database so the operator UI can create and tune profiles,
while the bundled ``DEFAULT_PROFILE`` stays the always-present fallback: a
database with no rows, or a malformed one, never stops the scorer.

The whole profile is one JSONB ``definition`` rather than twenty columns,
because an :class:`app.core.icp.ICPProfile` is itself the schema and the set of
weights will grow. ``core.icp`` validates the shape by constructing the
dataclass from it, so a row that round-trips is one the scorer can use.
"""

from __future__ import annotations

import uuid

from sqlalchemy import Boolean, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Str64, Str128, TimestampMixin, uuid_pk


class IcpProfileRow(Base, TimestampMixin):
    """One stored ICP profile definition."""

    __tablename__ = "icp_profiles"

    id: Mapped[uuid.UUID] = uuid_pk()
    #: Stable identifier the rest of the system keys on (brief.icp_profile_key,
    #: organization.icp_profile_key). Unique so a key names exactly one profile.
    key: Mapped[str] = mapped_column(Str64, nullable=False, index=True)
    name: Mapped[str] = mapped_column(Str128, nullable=False)
    #: The full ICPProfile, as produced by ICPProfile.as_dict().
    definition: Mapped[dict] = mapped_column(JSONB, nullable=False)
    #: Marks the profile used when a brief or organization names none. Exactly
    #: one row should carry this; the application enforces it on write.
    is_default: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )

    __table_args__ = (
        UniqueConstraint("key", name="uq_icp_profiles_key"),
    )
