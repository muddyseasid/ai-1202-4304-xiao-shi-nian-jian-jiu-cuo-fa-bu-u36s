from ..primitives import Problem
from collections import defaultdict

from .contracts import allow, refuse


def trace(identity, nodes):
    walked, seen = [], set()
    cursor = identity
    while cursor in nodes and cursor not in seen:
        page = nodes[cursor].row['fields']
        walked.append((cursor, page['page']))
        seen.add(cursor)
        if page['relation'] == 'original':
            return tuple(walked), None
        previous = page['replaces']
        if previous in nodes and nodes[previous].row['fields']['printed_at'] >= page['printed_at']:
            return (), 'PRINT_SEQUENCE_INCONSISTENT'
        cursor = previous
    return (), 'CHAIN_CYCLE' if cursor in seen else 'CHAIN_HAS_GAP'


def evaluate(hits, requirements, frame, states, intent):
    documents, rejected = {}, []
    for hit in hits:
        meta = hit.row['fields']
        if (meta['volume'], meta['part']) != (requirements.volume, requirements.part) or meta['printed_at'] > frame.at:
            rejected.append(refuse(hit, 'VOLUME_OR_PRINT_DATE_MISMATCH'))
        else:
            documents[hit.row['key']] = hit
    roots = defaultdict(list)
    for identity, document in documents.items():
        route, issue = trace(identity, documents)
        if issue:
            rejected.append(refuse(document, issue))
        else:
            roots[route[-1][0]].append((document, route))
    selected = []
    for alternatives in roots.values():
        alternatives.sort(key=lambda entry: (-entry[0].row['fields']['printed_at'], entry[0].row['key']))
        winner, path = alternatives[0]
        if len(path) == 1 and not requirements.original_ok:
            rejected.append(refuse(winner, 'NO_CURRENT_ERRATUM'))
        else:
            code = 'LATEST_CORRECTION' if len(path)>1 else 'ORIGINAL_PAGE'
            selected.append(allow(winner, code, float(len(path)), page=path[0][1], chain=path))
        for obsolete, route in alternatives[1:]:
            rejected.append(refuse(obsolete, 'SUPERSEDED_PRINT', page=route[0][1]))
    return sorted(selected, key=lambda entry: (-entry.value, entry.details['page'])) + rejected



def yearbook_chain(hit, requirements, frame):
    """Print age is measured against the request time."""
    listing = hit.row
    row = listing['fields']
    value = frame.at-row['printed_at']
    return {
        'edition_age_seconds': round(value, 6),
        'published_page': row['page'],
        'listing_revision': listing['revision'],
        'record_opens': listing['opens'],
        'record_closes': listing['closes'],
    }


def verify_need(self):
    if not 1800 <= self.volume <= 2100:
        raise Problem('YEARBOOK_VOLUME_OUTSIDE_ARCHIVE')



def page_disposition(requirements, confirmed, excluded):
    review = {
        'requested_year': requirements.volume,
        'bindery_part': requirements.part,
        'original_page_eligible': requirements.original_ok,
    }
    effects = {reason:0 for reason in ('CHAIN_HAS_GAP', 'SUPERSEDED_PRINT', 'LINEAGE_EVIDENCE_INSUFFICIENT')}
    measurements = {}
    for decision in confirmed:
        part = len(decision.details.get('chain',()))
        if part is not None:
            measurements[decision.hit.row['key']] = part
    for deferred in excluded:
        restriction = deferred.reason
        if restriction in effects:
            effects[restriction] += 1
    review['dispositions'] = effects
    review['lineage_review'] = sorted(entry.hit.row['key'] for entry in excluded
                                      if entry.reason == 'LINEAGE_EVIDENCE_INSUFFICIENT')
    review['observed_chain'] = measurements
    review['material_checks_complete'] = all(item.hit.row['revision']>0 for item in confirmed)
    return {'archival':review}
