"""Typed payload parsing and serialisation edges.

Every case runs the real parsers on real mappings and asserts either the
normalised model or the exact validation error. No doubles are used.
"""

from __future__ import annotations

import pytest

from flowforge_connectors.payloads import (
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
	SlackMessagePayload,
	SMTPEmailPayload,
	TwilioSMSPayload,
	parse_redis_payload,
	parse_s3_payload,
	payload_to_dict,
)


# ---------------------------------------------------------------- payload_to_dict


def test_mapping_input_is_copied_not_aliased() -> None:
	source = {"a": 1}
	converted = payload_to_dict(source)
	converted["a"] = 2
	assert source == {"a": 1}


def test_model_input_uses_its_own_to_payload() -> None:
	model = PassthroughPayload(body={"k": "v"})
	assert payload_to_dict(model) == {"k": "v"}


def test_unsupported_payload_type_is_rejected() -> None:
	with pytest.raises(PayloadValidationError, match="unsupported payload type: int"):
		payload_to_dict(42)  # type: ignore[arg-type]


# ---------------------------------------------------------------- passthrough and webhook


def test_passthrough_and_webhook_round_trip_their_body() -> None:
	assert PassthroughPayload.from_payload({"x": 1}).to_payload() == {"x": 1}
	assert HTTPWebhookPayload.from_payload({"y": 2}).to_payload() == {"y": 2}


# ---------------------------------------------------------------- slack


def test_slack_blocks_are_copied_and_round_trip() -> None:
	model = SlackMessagePayload.from_payload({"text": "hi", "blocks": [{"type": "section"}]})
	assert model.blocks == [{"type": "section"}]
	assert model.to_payload() == {"text": "hi", "blocks": [{"type": "section"}]}


def test_slack_without_blocks_omits_them_from_the_payload() -> None:
	model = SlackMessagePayload.from_payload({"text": "plain"})
	assert model.blocks is None
	assert model.to_payload() == {"text": "plain"}


@pytest.mark.parametrize("blocks", ["not-a-list", b"bytes", 7])
def test_slack_blocks_must_be_a_sequence_not_text(blocks) -> None:
	with pytest.raises(PayloadValidationError, match="'blocks' must be a list of objects"):
		SlackMessagePayload.from_payload({"text": "x", "blocks": blocks})


def test_slack_block_entries_must_all_be_objects() -> None:
	with pytest.raises(PayloadValidationError, match="'blocks' must be a list of objects"):
		SlackMessagePayload.from_payload({"text": "x", "blocks": [{"ok": 1}, "bad"]})


# ---------------------------------------------------------------- twilio


def test_twilio_requires_non_empty_recipient_and_body() -> None:
	model = TwilioSMSPayload.from_payload({"to": "+15550100", "body": "hello"})
	assert model.to_payload() == {"to": "+15550100", "body": "hello"}
	with pytest.raises(PayloadValidationError, match="'body'"):
		TwilioSMSPayload.from_payload({"to": "+15550100", "body": ""})


# ---------------------------------------------------------------- redis


def test_redis_get_round_trips_with_its_operation() -> None:
	model = RedisGetPayload.from_payload({"key": "k"})
	assert model.to_payload() == {"op": "get", "key": "k"}


def test_redis_set_keeps_ttl_only_when_given() -> None:
	with_ttl = RedisSetPayload.from_payload({"key": "k", "value": 1, "ttl_seconds": 30})
	assert with_ttl.to_payload() == {"op": "set", "key": "k", "value": 1, "ttl_seconds": 30}
	without = RedisSetPayload.from_payload({"key": "k", "value": 1})
	assert "ttl_seconds" not in without.to_payload()


def test_redis_set_rejects_a_non_integer_ttl() -> None:
	with pytest.raises(PayloadValidationError, match="'ttl_seconds' must be an integer"):
		RedisSetPayload.from_payload({"key": "k", "value": 1, "ttl_seconds": "30"})


def test_redis_publish_round_trips() -> None:
	model = RedisPublishPayload.from_payload({"channel": "orders", "value": {"id": 1}})
	assert model.to_payload() == {"op": "publish", "channel": "orders", "value": {"id": 1}}


def test_redis_lpush_round_trips() -> None:
	model = RedisLPushPayload.from_payload({"key": "queue", "value": "job"})
	assert model.to_payload() == {"op": "lpush", "key": "queue", "value": "job"}


def test_parse_redis_defaults_to_get_and_dispatches_by_op() -> None:
	assert isinstance(parse_redis_payload({"key": "k"}), RedisGetPayload)
	assert isinstance(parse_redis_payload({"op": "publish", "channel": "c"}), RedisPublishPayload)


def test_parse_redis_rejects_an_unknown_operation() -> None:
	with pytest.raises(PayloadValidationError, match="unknown op 'flushall'"):
		parse_redis_payload({"op": "flushall", "key": "k"})


# ---------------------------------------------------------------- s3


def test_s3_content_accepts_bytes_or_text_and_defaults_the_type() -> None:
	as_text = S3PutObjectPayload.from_payload({"bucket": "b", "key": "k", "content": "héllo"})
	assert as_text.content == "héllo".encode()
	assert as_text.content_type == "application/octet-stream"
	as_bytes = S3PutObjectPayload.from_payload({"bucket": "b", "key": "k", "content": b"\x00"})
	assert as_bytes.content == b"\x00"


def test_s3_content_of_other_types_is_rejected() -> None:
	with pytest.raises(PayloadValidationError, match="'content' must be bytes or string"):
		S3PutObjectPayload.from_payload({"bucket": "b", "key": "k", "content": 5})


def test_s3_none_content_type_falls_back_to_the_default() -> None:
	model = S3PutObjectPayload.from_payload({"bucket": "b", "key": "k", "content_type": None})
	assert model.content_type == "application/octet-stream"


def test_s3_non_string_content_type_is_rejected() -> None:
	with pytest.raises(PayloadValidationError, match="'content_type' must be a string"):
		S3PutObjectPayload.from_payload({"bucket": "b", "key": "k", "content_type": 3})


def test_s3_put_object_round_trips() -> None:
	model = S3PutObjectPayload.from_payload({"bucket": "b", "key": "k", "content": b"x", "content_type": "text/plain"})
	assert model.to_payload() == {"bucket": "b", "key": "k", "content": b"x", "content_type": "text/plain"}


def test_s3_presigned_put_round_trips() -> None:
	model = S3PresignedPutPayload.from_payload({"presigned_url": "https://s3.example/u", "content": "data"})
	assert model.to_payload() == {
		"presigned_url": "https://s3.example/u",
		"content": b"data",
		"content_type": "application/octet-stream",
	}


def test_parse_s3_selects_presigned_when_a_url_is_present() -> None:
	assert isinstance(parse_s3_payload({"presigned_url": "https://s3.example/u"}), S3PresignedPutPayload)
	assert isinstance(parse_s3_payload({"bucket": "b", "key": "k"}), S3PutObjectPayload)


# ---------------------------------------------------------------- hubspot


def test_hubspot_create_needs_no_id_and_round_trips() -> None:
	model = HubSpotObjectPayload.from_payload({"op": "create_contact", "properties": {"email": "a@b.c"}})
	assert model.id is None
	assert model.to_payload() == {"op": "create_contact", "properties": {"email": "a@b.c"}}


def test_hubspot_update_requires_an_id_and_keeps_it() -> None:
	model = HubSpotObjectPayload.from_payload({"op": "update_deal", "id": "42", "properties": {"stage": "won"}})
	assert model.to_payload() == {"op": "update_deal", "properties": {"stage": "won"}, "id": "42"}
	with pytest.raises(PayloadValidationError, match="'id' is required for HubSpot update"):
		HubSpotObjectPayload.from_payload({"op": "update_contact", "properties": {}})


def test_hubspot_rejects_unknown_operations() -> None:
	with pytest.raises(PayloadValidationError, match="unknown op 'delete_deal'"):
		HubSpotObjectPayload.from_payload({"op": "delete_deal", "properties": {}})


def test_hubspot_properties_must_be_an_object() -> None:
	with pytest.raises(PayloadValidationError, match="'properties' must be an object"):
		HubSpotObjectPayload.from_payload({"op": "create_deal", "properties": ["nope"]})


# ---------------------------------------------------------------- postgres and smtp


def test_postgres_defaults_params_and_round_trips() -> None:
	model = PostgresQueryPayload.from_payload({"sql": "select 1"})
	assert model.to_payload() == {"sql": "select 1", "params": {}}


def test_postgres_params_must_be_an_object() -> None:
	with pytest.raises(PayloadValidationError, match="'params' must be an object"):
		PostgresQueryPayload.from_payload({"sql": "select $1", "params": [1]})


def test_smtp_defaults_and_round_trips() -> None:
	model = SMTPEmailPayload.from_payload({"to": "a@b.c"})
	assert model.to_payload() == {"to": "a@b.c", "subject": "(no subject)", "body": "", "body_html": ""}


def test_smtp_optional_fields_accept_none_as_their_default() -> None:
	model = SMTPEmailPayload.from_payload({"to": "a@b.c", "subject": None, "body": None, "body_html": None})
	assert model.subject == "(no subject)"
	assert model.body == ""
	assert model.body_html == ""


def test_smtp_rejects_a_non_string_body() -> None:
	with pytest.raises(PayloadValidationError, match="'body' must be a string"):
		SMTPEmailPayload.from_payload({"to": "a@b.c", "body": 9})
