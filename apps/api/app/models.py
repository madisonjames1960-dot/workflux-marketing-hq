"""Imports every model so SQLAlchemy and Alembic see the full schema."""

from app.ai.chat_models import ChatMessage, ChatSettings, ChatThread
from app.ai.models import (
    AIUsageRecord,
    ModelPolicy,
    ModelProvider,
)
from app.core.rate_limit_model import RateLimitCounter
from app.modules.analytics.models import ChannelMetric
from app.modules.audit.models import AuditEvent
from app.modules.billing.models import Payment, PaystackPlan, Subscription
from app.modules.business.models import BrandProfile, BusinessProfile
from app.modules.content.models import Campaign, ContentItem, ContentReview, MarketingPlan
from app.modules.crm.models import Lead, LeadActivity, LeadForm, LeadFormRoute
from app.modules.email.models import EmailLog
from app.modules.identity.models import EmailToken, MfaRecoveryCode, User, UserMfa, UserSession
from app.modules.integrations.models import ConnectedAccount, PublishAttempt
from app.modules.integrations.profiles import SocialProfile
from app.modules.library.models import BrandAsset, KnowledgeChunk, KnowledgeDocument
from app.modules.messaging.models import (
    Audience,
    MessageCampaign,
    MessageDelivery,
    SendingAccount,
    Suppression,
)
from app.modules.organizations.models import (
    Membership,
    Organization,
    Permission,
    Role,
    RolePermission,
    Workspace,
)
from app.modules.platform.models import PlatformAdmin, SupportAccessGrant
from app.modules.protection.models import (
    BrandThreat,
    ProtectionSettings,
    ThreatEvent,
    WebsiteHealth,
)
from app.modules.team.models import Invitation

__all__ = [
    "Audience",
    "MessageCampaign",
    "MessageDelivery",
    "SendingAccount",
    "Suppression",
    "SocialProfile",
    "ChatMessage",
    "ChatSettings",
    "ChatThread",
    "AIUsageRecord",
    "AuditEvent",
    "BrandThreat",
    "WebsiteHealth",
    "Campaign",
    "ProtectionSettings",
    "ThreatEvent",
    "ChannelMetric",
    "ConnectedAccount",
    "PublishAttempt",
    "Lead",
    "LeadActivity",
    "LeadForm",
    "LeadFormRoute",
    "ContentItem",
    "ContentReview",
    "MarketingPlan",
    "BrandAsset",
    "KnowledgeChunk",
    "KnowledgeDocument",
    "BrandProfile",
    "BusinessProfile",
    "EmailLog",
    "EmailToken",
    "Invitation",
    "Membership",
    "MfaRecoveryCode",
    "ModelPolicy",
    "ModelProvider",
    "Organization",
    "Payment",
    "PaystackPlan",
    "Permission",
    "PlatformAdmin",
    "RateLimitCounter",
    "Role",
    "RolePermission",
    "Subscription",
    "SupportAccessGrant",
    "User",
    "UserMfa",
    "UserSession",
    "Workspace",
]
