"""flowforge-connectors — Connector SDK and 10 starter connectors.

Import what you need::

    from flowforge_connectors import HTTPWebhookConnector, SlackConnector
    from flowforge_connectors.base import ConnectorBase, ConnectorResult
"""

from .base import ConnectorBase, ConnectorResult
from .github import GitHubWebhookVerifier
from .http import HTTPWebhookConnector
from .http_policy import HTTPRateLimitPolicy, HTTPRequestPolicy, HTTPRetryPolicy
from .hubspot import HubSpotConnector
from .kafka import KafkaTrigger
from .payloads import (
	HTTPWebhookPayload,
	HubSpotObjectPayload,
	PassthroughPayload,
	PayloadValidationError,
	PostgresQueryPayload,
	RedisGetPayload,
	RedisLPushPayload,
	RedisPublishPayload,
	RedisSetPayload,
	S3PresignedPutPayload,
	S3PutObjectPayload,
	SMTPEmailPayload,
	SlackMessagePayload,
	TwilioSMSPayload,
)
from .postgres import PostgresQueryConnector
from .redis_conn import RedisConnector
from .s3 import S3Connector
from .slack import SlackConnector
from .smtp import SMTPConnector
from .sqs import SQSTrigger
from .stripe import StripeWebhookVerifier
from .twilio import TwilioSMSConnector

__all__ = [
	"ConnectorBase",
	"ConnectorResult",
	"GitHubWebhookVerifier",
	"HTTPWebhookConnector",
	"HTTPWebhookPayload",
	"HTTPRateLimitPolicy",
	"HTTPRequestPolicy",
	"HTTPRetryPolicy",
	"HubSpotConnector",
	"HubSpotObjectPayload",
	"KafkaTrigger",
	"PassthroughPayload",
	"PayloadValidationError",
	"PostgresQueryConnector",
	"PostgresQueryPayload",
	"RedisConnector",
	"RedisGetPayload",
	"RedisLPushPayload",
	"RedisPublishPayload",
	"RedisSetPayload",
	"S3Connector",
	"S3PresignedPutPayload",
	"S3PutObjectPayload",
	"SlackConnector",
	"SlackMessagePayload",
	"SMTPConnector",
	"SMTPEmailPayload",
	"SQSTrigger",
	"StripeWebhookVerifier",
	"TwilioSMSConnector",
	"TwilioSMSPayload",
]
