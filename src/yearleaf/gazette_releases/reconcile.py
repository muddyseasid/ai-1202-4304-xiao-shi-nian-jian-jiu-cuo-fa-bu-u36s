from collections import defaultdict
from ..primitives import Problem


def pending_changes(previous, shipment):
    for edit in shipment:
        identity = edit['key']
        known = previous.rows.get(identity)
        cancelled = previous.tombstones.get(identity,0)
        head_revision = max(cancelled,known['revision'] if known else 0)
        if edit['revision'] < head_revision:
            raise Problem('STALE_SOURCE_REVISION',identity,409)
        if edit['revision'] == head_revision:
            if edit == known or (edit['withdraw'] and edit['revision'] == cancelled):
                yield identity,None
            else:
                raise Problem('EDITION_RECORD_CONFLICT',identity,409)
        else:
            yield identity,edit


def apply_changes(previous, incoming):
    verified = dict(pending_changes(previous,incoming))
    active = {name:item for name,item in previous.rows.items() if verified.get(name) is None}
    tombstones = dict(previous.tombstones)
    audience = {ref:roles for ref,roles in previous.scoped.items() if verified.get(ref) is None}
    new = []
    for identifier, patch in verified.items():
        if not patch:
            continue
        new.append(identifier)
        if patch['withdraw']:
            tombstones[identifier] = patch['revision']
        else:
            active[identifier] = patch
            audience[identifier] = patch['audience']
    return active,tombstones,audience,sorted(new),sorted(verified.keys()-set(new))


def recover_catalog(active, archive):
    withdrawn = active.tombstones
    saved = {name:record for name,record in archive.rows.items() if record['revision'] > withdrawn.get(name,0)}
    for ref in saved.keys() & active.scoped.keys():
        before = saved[ref]['audience']
        after = active.scoped[ref]
        if 'all' in before:
            saved[ref] = {**saved[ref],'audience':sorted(after)}
        elif 'all' not in after:
            saved[ref] = {**saved[ref],'audience':sorted(role for role in before if role in after)}
    return saved,dict(withdrawn),dict(active.scoped)


def lineage(root_id, pages):
    current, traversed = root_id, set()
    ordered = []
    while current not in traversed:
        if current not in pages:
            return None, 'ANCESTOR_NOT_IN_RELEASE'
        traversed.add(current)
        child = pages[current]['fields']
        ordered.append(child['page'])
        if child['relation'] == 'original':
            return ordered, None
        parent = pages.get(child['replaces'])
        if parent:
            origin = parent['fields']
            if (origin['volume'], origin['part']) != (child['volume'], child['part']):
                return None, 'CROSSES_EDITION_SECTION'
            if origin['printed_at'] >= child['printed_at']:
                return None, 'PRINTED_BEFORE_ANCESTOR'
        current = child['replaces']
    return None, 'CORRECTION_CYCLE'


def summarize_change(before, after):
    notices = defaultdict(list)
    broken = {}
    previous_page_lost = []
    for announcement in sorted(after):
        leaf = after[announcement]['fields']
        trail, obstacle = lineage(announcement, after)
        if obstacle:
            broken[announcement] = obstacle
            if announcement in before and lineage(announcement, before)[1] is None:
                previous_page_lost.append(announcement)
            continue
        volume = f"{leaf['volume']}/{leaf['part']}"
        notices[volume].append({'notice': announcement, 'pages_from_latest': trail, 'prints': len(trail)})
    return {'chains_by_volume': dict(notices), 'unresolved_errata': broken, 'newly_orphaned': previous_page_lost,
            'conflicting_successors': conflicting_successors(after)}


def recover_rows(active, archive):
    restored, withdrawals, scope = recover_catalog(active,archive)
    # A proof marked for a withdrawn ancestor may remain in the archive, but it cannot be used to locate a live page.
    impacted = []
    for notice, bibliographic_entry in restored.items():
        page = bibliographic_entry['fields']
        if page['relation'] == 'correction' and page['replaces'] in withdrawals and page['replaces'] not in restored:
            impacted.append(notice)
    for notice in impacted:
        current = restored[notice]
        current_audience = set(current['audience'])
        reviewers = current_audience & {'reviewer','operator'} if 'all' not in current_audience else {'reviewer','operator'}
        restored[notice] = dict(current,audience=sorted(reviewers))
    return restored, withdrawals, scope


def conflicting_successors(pages):
    transfer = defaultdict(list)
    for ref, proof in sorted(pages.items()):
        registry = proof['fields']
        if registry['relation'] != 'correction' or lineage(ref,pages)[1] is not None:
            continue
        source = registry['replaces']
        transfer[source,registry['printed_at']].append((ref,registry['page']))
    return [{'ancestor': source,'printed_at': written,'proposed_pages': [page for _,page in steps],
             'releases': [identity for identity,_ in steps]} for (source,written),steps in sorted(transfer.items())
            if len({page for _,page in steps}) > 1]
