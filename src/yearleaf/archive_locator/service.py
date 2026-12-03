from collections import Counter

from .present import render
from ..primitives import Problem, decode, fingerprint, stable


from operator import itemgetter


def find(connection, owner, request, requested):
    result = connection.execute(f'SELECT {requested} FROM served_requests WHERE (owner,request_id) = (?,?)',(owner,request))
    return result.fetchone()


def stored(connection, owner, request):
    found = find(connection,owner,request,'edition,signal_head,question,input_stamp,response')
    if not found:
        return None
    resolved = dict(found)
    response = decode(resolved.pop('response'))
    return resolved|{'result':response}


def guard(connection, owner, request, message):
    stored = find(connection,owner,request,'input_stamp,response')
    identity = fingerprint(message)
    if stored is None:
        return None,identity
    if stored['input_stamp'] != identity:
        raise Problem('REQUEST_ID_CONFLICT','request',409)
    return {'result':decode(stored['response'])},identity


def issue(connection, original, owner, stamp, frame, terms, retrieval, policy):
    new_receipt = render(frame,terms,retrieval,policy)
    itemized = new_receipt.summary()
    payload = stable(itemized)
    if original and payload == stable(original['result']):
        return itemized
    sql = '''INSERT OR REPLACE INTO served_requests
       (owner,request_id,input_stamp,edition,signal_head,question,response) VALUES (:owner,:req,:sign,:seq,:head,:query,:json)'''
    packet = {'owner':owner,'req':new_receipt.request,'sign':stamp,'seq':new_receipt.edition,
              'head':new_receipt.signal_head,'query':terms.original,'json':payload}
    connection.execute(sql,packet)
    return itemized


def previous(connection, actor, follows):
    proof = find(connection,actor,follows,'edition,question') if follows is not None else None
    return dict(proof) if proof is not None else None


def reconcile(connection, capacity=150):
    recent = connection.execute("SELECT response FROM served_requests ORDER BY rowid DESC LIMIT ?",(capacity,))
    receipts = tuple(decode(row[0]) for row in recent)
    reasons = Counter()
    for receipt in receipts:
        counts = receipt['metrics']
        if counts['considered'] != counts['eligible'] + counts['withheld']:
            raise RuntimeError('stored disposition does not reconcile')
        reasons.update(receipt['filters'])
    return {'recent_receipts':len(receipts),'outcomes':dict(Counter(r['status'] for r in receipts)),
            'by_edition':dict(Counter(str(r['edition']) for r in receipts)),
            'observed_signal_head':max((r['signal_head'] for r in receipts),default=0),
            'uncovered':sum(not r['metrics']['query_coverage'] for r in receipts),
            'reason_totals':dict(reasons),'yearbook_pointer':inspect_archive_locators(receipts)}


def inspect_archive_locators(checks):
    edges, substitutions = set(), {}
    broken_lineages = 0
    review_pending = 0
    for pointer in checks:
        broken_lineages += sum(pointer['filters'].get(label, 0) for label in ('CHAIN_HAS_GAP','CHAIN_CYCLE','PRINT_SEQUENCE_INCONSISTENT'))
        review_pending += pointer['filters'].get('LINEAGE_EVIDENCE_INSUFFICIENT', 0)
        for notice in pointer['rows']:
            lineage = notice['details']['chain']
            if len(lineage) > 1:
                for newer, older in zip(lineage, lineage[1:]):
                    edges.add((older[0],newer[0]))
                substitutions.setdefault(lineage[-1][1], set()).add(lineage[0][1])
    return {'recognized_links': sorted(edges), 'superseding_pages': {str(page): sorted(corrections)
                          for page,corrections in sorted(substitutions.items())},
            'unresolved_retrieval_chains': broken_lineages, 'lineage_review_pending': review_pending,
            'correction_changes': correction_followups(checks)}


def correction_followups(lookups):
    active = {}
    for pointer in lookups:
        snapshot = pointer['edition']
        for entry in pointer['rows']:
            chain = entry['details']['chain']
            original = chain[-1][0]
            active.setdefault(original,{})[snapshot] = {'page':chain[0][1],'notice':chain[0][0],'chain_length':len(chain)}
    histories = []
    for key, timeline in sorted(active.items()):
        if len({page['page'] for page in timeline.values()}) > 1:
            history = [dict(location, edition=edition) for edition,location in sorted(timeline.items())]
            histories.append({'original_id':key,'retrieved_locations':history})
    return histories
