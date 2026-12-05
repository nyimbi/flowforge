from __future__ import annotations

from flowforge.dsl.form_spec import FormSpec, Field, FormFieldOption
from flowforge.dsl.form_validation import validate_form_values, FieldError


def _spec(fields):
    return FormSpec(id="s", version="1", title="t", fields=fields)


def test_required_missing():
    spec = _spec([Field(id="name", kind="text", required=True)])
    errs = validate_form_values(spec, {})
    assert len(errs) == 1 and errs[0].field == "name" and errs[0].code == "required"


def test_required_empty_string():
    spec = _spec([Field(id="name", kind="text", required=True)])
    errs = validate_form_values(spec, {"name": ""})
    assert len(errs) == 1 and errs[0].code == "required"


def test_unknown_key():
    spec = _spec([Field(id="name", kind="text", required=False)])
    errs = validate_form_values(spec, {"zzz": 1})
    assert any(e.field == "zzz" and e.code == "unknown_field" for e in errs)


def test_text_max_length():
    spec = _spec([Field(id="name", kind="text", validation={"max_length": 3})])
    errs = validate_form_values(spec, {"name": "abcd"})
    assert any(e.code == "max_length" for e in errs)


def test_number_rejects_bool():
    spec = _spec([Field(id="n", kind="number")])
    errs = validate_form_values(spec, {"n": True})
    assert any(e.code == "type" for e in errs)


def test_money_bad_amount():
    spec = _spec([Field(id="m", kind="money")])
    errs = validate_form_values(spec, {"m": {"amount": "1.23456", "currency": "USD"}})
    assert any(e.code == "format" for e in errs)


def test_money_ok():
    spec = _spec([Field(id="m", kind="money")])
    errs = validate_form_values(spec, {"m": {"amount": "-10.5", "currency": "KES"}})
    assert errs == []


def test_datetime_naive():
    spec = _spec([Field(id="d", kind="datetime")])
    errs = validate_form_values(spec, {"d": "2026-06-01T10:00:00"})
    assert any(e.code == "format" for e in errs)


def test_enum_not_option():
    spec = _spec([Field(id="e", kind="enum", options=[FormFieldOption(v="a"), FormFieldOption(v="b")])])
    errs = validate_form_values(spec, {"e": "x"})
    assert any(e.code == "enum" for e in errs)


def test_phone_ok():
    spec = _spec([Field(id="p", kind="phone")])
    errs = validate_form_values(spec, {"p": "+254 700 000000"})
    assert errs == []


def test_phone_bad():
    spec = _spec([Field(id="p", kind="phone")])
    errs = validate_form_values(spec, {"p": "abc"})
    assert any(e.code == "pattern" for e in errs)


def test_address_missing_country():
    spec = _spec([Field(id="a", kind="address")])
    errs = validate_form_values(spec, {"a": {"line1": "x", "city": "y"}})
    assert any(e.code == "format" for e in errs)


def test_signature_too_large():
    import base64
    big = "A" * (200 * 1024 + 10)
    payload = base64.b64encode(big.encode()).decode()
    spec = _spec([Field(id="s", kind="signature")])
    errs = validate_form_values(spec, {"s": "data:image/png;base64," + payload})
    assert any(e.code == "format" for e in errs)


def test_text_min_length_and_pattern():
    spec = _spec([Field(id="x", kind="text", validation={"min_length": 3, "pattern": "^[A-Z]+$"})])
    assert any(e.code == "min_length" for e in validate_form_values(spec, {"x": "ab"}))
    assert any(e.code == "pattern" for e in validate_form_values(spec, {"x": "abc"}))
    assert validate_form_values(spec, {"x": "ABC"}) == []


def test_text_wrong_type():
    spec = _spec([Field(id="x", kind="text")])
    assert any(e.code == "type" for e in validate_form_values(spec, {"x": 1}))


def test_number_min_max():
    spec = _spec([Field(id="x", kind="number", validation={"min": 1, "max": 3})])
    assert any(e.code == "min" for e in validate_form_values(spec, {"x": 0}))
    assert any(e.code == "max" for e in validate_form_values(spec, {"x": 4}))
    assert validate_form_values(spec, {"x": 2}) == []


def test_number_wrong_type():
    spec = _spec([Field(id="x", kind="number")])
    assert any(e.code == "type" for e in validate_form_values(spec, {"x": "a"}))


def test_money_bad_currency_and_type():
    spec = _spec([Field(id="x", kind="money")])
    assert any(e.code == "format" for e in validate_form_values(spec, {"x": "not a dict"}))
    assert any(e.code == "format" for e in validate_form_values(spec, {"x": {"amount": "1", "currency": "usd"}}))


def test_date_and_datetime_formats():
    spec = _spec([Field(id="d", kind="date"), Field(id="t", kind="datetime")])
    assert any(e.field == "d" and e.code == "format" for e in validate_form_values(spec, {"d": "bad"}))
    assert any(e.field == "t" and e.code == "format" for e in validate_form_values(spec, {"t": "bad"}))
    assert validate_form_values(spec, {"d": "2026-01-01", "t": "2026-01-01T00:00:00Z"}) == []


def test_party_ref_document_ref_lookup():
    spec = _spec([Field(id="p", kind="party_ref"), Field(id="d", kind="document_ref"), Field(id="l", kind="lookup")])
    errs = validate_form_values(spec, {"p": 1, "d": 2, "l": 3})
    assert len(errs) == 3
    assert validate_form_values(spec, {"p": "x", "d": "y", "l": "z"}) == []


def test_email_phone_address_file_boolean():
    spec = _spec([
        Field(id="e", kind="email"), Field(id="p", kind="phone"),
        Field(id="a", kind="address"), Field(id="f", kind="file"),
        Field(id="b", kind="boolean"),
    ])
    errs = validate_form_values(spec, {"e": "bad", "p": "abc", "a": {}, "f": 1, "b": "yes"})
    codes = {(e.field, e.code) for e in errs}
    assert ("e", "pattern") in codes
    assert ("p", "pattern") in codes
    assert ("a", "format") in codes
    assert ("f", "type") in codes
    assert ("b", "type") in codes
    assert validate_form_values(spec, {"e": "a@b.com", "p": "+254 700", "a": {"line1": "x", "city": "y", "country": "KE"}, "f": "x", "b": True}) == []


def test_signature_bad_prefix():
    spec = _spec([Field(id="s", kind="signature")])
    assert any(e.code == "format" for e in validate_form_values(spec, {"s": "not-a-data-uri"}))
