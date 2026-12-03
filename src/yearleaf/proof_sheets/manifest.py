from collections import defaultdict

from .contracts import Listing
from ..primitives import Problem, fingerprint, integer, key, real, text, vector, words


from dataclasses import dataclass

@dataclass(frozen=True)
class ProofSheetsAttributes:
    volume: int
    part: str
    page: int
    relation: str
    replaces: str
    printed_at: int

    @classmethod
    def read(cls, attributes):
        unknown = sorted(set(attributes) - {'volume', 'part', 'page', 'relation', 'replaces', 'printed_at'})
        if unknown:
            raise Problem('UNRECOGNIZED_ATTRIBUTE', unknown[0])
        if 'volume' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'volume')
        volume = integer(attributes['volume'], 'volume', 1800, 2100)
        if 'part' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'part')
        part = text(attributes['part'], 'part', 96)
        if 'page' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'page')
        page = integer(attributes['page'], 'page', 1, 9999)
        if 'relation' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'relation')
        relation = text(attributes['relation'], 'relation', 96)
        if relation not in ('correction', 'original'):
            raise Problem('ATTRIBUTE_OUT_OF_DOMAIN', 'relation')
        if 'replaces' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'replaces')
        replaces = text(attributes['replaces'], 'replaces', 96)
        if 'printed_at' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'printed_at')
        printed_at = integer(attributes['printed_at'], 'printed_at')
        return cls(
            volume=volume,
            part=part,
            page=page,
            relation=relation,
            replaces=replaces,
            printed_at=printed_at,
        )

    def export(self):
        return {
            'volume': self.volume,
            'part': self.part,
            'page': self.page,
            'relation': self.relation,
            'replaces': self.replaces,
            'printed_at': self.printed_at,
        }


def correction_has_ancestor(fields):
    if (fields['relation'] == 'original') != (fields['replaces'] == 'root'):
        raise Problem('ERRATUM_ANCESTOR_REQUIRED')


def validate_fields(fields, schema):
    verified = ProofSheetsAttributes.read(fields).export()
    correction_has_ancestor(verified)
    return verified


def review_rows(stream, policy, market):
    versions = defaultdict(list)
    rejected = []
    for line, raw in enumerate(stream, 1):
        try:
            listing = Listing.read(raw, market)
            row = listing.envelope()
            if not listing.withdraw:
                row['fields'] = validate_fields(listing.fields, policy)
        except Problem as error:
            rejected.append({'line': line, **error.response()})
            continue
        versions[listing.key].append((line, row))
    ordered = []
    for identity, changes in versions.items():
        revisions = defaultdict(list)
        for file_line, content in changes:
            revisions[content['revision']].append((file_line, content))
        latest_revision = max(revisions)
        for revision in sorted(revisions, reverse=True):
            entries = revisions[revision]
            contents = {fingerprint(body) for _,body in entries}
            if revision < latest_revision:
                discarded = entries
                reason = 'SUPERSEDED_INGEST_VERSION'
            elif len(contents) > 1:
                discarded = entries
                reason = 'HEAD_REQUIRES_RECONCILIATION'
            else:
                ordered.append(entries[0][1])
                discarded = entries[1:]
                reason = 'DUPLICATED_INGEST_VERSION'
            rejected.extend(dict(line=line,error=reason,key=identity) for line,_ in discarded)
    ordered.sort(key=lambda item: item['key'])
    return ordered, sorted(rejected, key=lambda issue: issue['line'])
