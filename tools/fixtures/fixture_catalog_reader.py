"""Decode the general fixture catalog without collapsing JSON field identities."""
import json


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError('DUPLICATE_CATALOG_FIELD')
    return fields


def decode_fixture_catalog(raw):
    return json.loads(raw, object_pairs_hook=_unique_fields)


def read_fixture_catalog(path):
    return decode_fixture_catalog(path.read_bytes())
