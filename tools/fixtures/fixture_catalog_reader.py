"""Decode the general fixture catalog without collapsing JSON field identities."""
import json


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError('DUPLICATE_CATALOG_FIELD')
    return fields


def read_fixture_catalog(path):
    return json.loads(path.read_bytes(), object_pairs_hook=_unique_fields)
