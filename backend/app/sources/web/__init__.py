"""Web-based sources: the company's own site, operator lists, and directories."""

from app.sources.web.association_directory import AssociationDirectoryAdapter  # noqa: F401
from app.sources.web.domain_list import DomainListAdapter  # noqa: F401

__all__ = ["AssociationDirectoryAdapter", "DomainListAdapter"]
