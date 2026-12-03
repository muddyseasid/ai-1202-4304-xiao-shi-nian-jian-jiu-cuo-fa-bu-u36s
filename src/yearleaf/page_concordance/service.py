from functools import lru_cache
from .contracts import Hit, Retrieval, visible_listing
from .postings import Postings, domain_lane, lineage_recovery, rank_fuse
from ..primitives import Problem, decode, stable


ROUTE_LABELS = ('lexical','facet','domain','lineage')


@lru_cache(maxsize=12)
def scoped_index(serialized, stamp):
    return Postings(decode(serialized))


def retrieve(intent, edition, frame, live, superseded=()):
    labels = (edition.number, edition.stamp)
    if labels != (intent.edition,intent.stamp) or live.edition != labels[0]:
        raise Problem('RETRIEVAL_VERSION_CHANGED',status=409)
    pool = tuple(row for reference,row in sorted(edition.rows.items())
                 if visible_listing(row,frame.actor,frame.at,live.states.get(reference)))
    if not pool or not intent.positive:
        return Retrieval(*labels,(),len(pool),dict.fromkeys(ROUTE_LABELS,0))
    indexed = scoped_index(stable(pool),intent.stamp)
    terms = intent.positive
    visible = indexed.eligible(intent.excluded)
    broad = indexed.lexical(terms,visible)
    exact = indexed.secondary(terms,visible)
    palette = domain_lane(indexed,intent,set(broad).union(exact))
    counts = dict(zip(ROUTE_LABELS[:3],(len(broad),len(exact),len(palette)),strict=True))
    counts['lineage'] = 0
    scores = rank_fuse(dict(zip(ROUTE_LABELS[:3],(broad,exact,palette),strict=True)),max(16,frame.size*4))
    ledger = []
    for ref in sorted(scores,key=lambda ref:(-scores[ref][0],ref)):
        rating,evidence = scores[ref]
        entity = indexed.documents[ref]
        ledger.append(Hit(entity,rating,evidence,indexed.matched(ref,terms),labels[0]))
    review = ()
    if not ledger and superseded:
        recovered, held = lineage_recovery(intent,edition.rows,pool,visible,superseded)
        for row,rating in recovered:
            ledger.append(Hit(row,rating,('lineage',),indexed.matched(row['key'],terms),labels[0]))
        ledger.sort(key=lambda hit:(-hit.score,hit.row['key']))
        counts['lineage'] = len(recovered)
        review = tuple(Hit(row,0.0,('lineage',),(),labels[0]) for row in held)
    return Retrieval(*labels,tuple(ledger),len(pool),counts,review)
