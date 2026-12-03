from collections import Counter, defaultdict
from math import log1p
import re
import unicodedata


UNIT = re.compile(r'[\u3400-\u9fff]+|[^\W_]+', re.UNICODE)


def searchable(value):
    return unicodedata.normalize('NFKC', value).casefold()


def fragments(value):
    bits = []
    for word in UNIT.findall(searchable(value)):
        bits.append(word)
        if all('\u3400' <= ch <= '\u9fff' for ch in word):
            bits.extend(word[i:i+2] for i in range(len(word) - 1))
    return bits


from collections import defaultdict
from math import log


def field_grams(title, text, anchors):
    headline = Counter(fragments(title))
    paragraphs = Counter(fragments(text))
    keywords = Counter({part:1 for entry in anchors for part in fragments(entry)})
    return headline, paragraphs, keywords


class Postings:
    def __init__(self, rows):
        self.documents = {}
        self.tags = {}
        self.display = {}
        self.terms = defaultdict(dict)
        populations = [0,0,0]
        self.lengths = {}
        for row in rows:
            handle = row['key']
            self.documents[handle] = row
            label = searchable(row['label'])
            description = searchable(row['body'])
            self.display[handle] = (label,description)
            terms = tuple(searchable(tag) for tag in row['tags'])
            self.tags[handle] = terms
            fields = field_grams(label,description,terms)
            counts = tuple(sum(field.values()) for field in fields)
            self.lengths[handle] = counts
            for position,length in enumerate(counts):
                populations[position] += length
            for symbol in set().union(*fields):
                self.terms[symbol][handle] = tuple(field.get(symbol,0) for field in fields)
        self.mean = tuple(max(1, mass/max(1,len(rows))) for mass in populations)

    def lexical(self, query, eligible):
        evidence = defaultdict(float)
        requests = set(word for unit in query for word in fragments(unit))
        for symbol in sorted(requests):
            matched = self.terms.get(symbol)
            if not matched:
                continue
            inverse_frequency = log(1+(len(self.documents)-len(matched)+.5)/(len(matched)+.5))
            for candidate, occurrences in matched.items():
                if candidate not in eligible:
                    continue
                ranked = zip(occurrences,self.lengths[candidate],self.mean,(2.5,1.0,2.0))
                weighted = sum(bias*appear/(0.4+0.6*length/mean) for appear,length,mean,bias in ranked)
                evidence[candidate] += inverse_frequency * weighted / (1.1+weighted)
        return evidence

    def eligible(self, negative):
        denied = {name for name, fields in self.display.items()
                  if any(any(term in field for field in (*fields, *self.tags[name])) for term in negative)}
        return self.documents.keys() - denied

    def matched(self, name, terms):
        title, detail = self.display[name]
        return tuple(term for term in terms if term in title or term in detail or term in self.tags[name])

    def secondary(self, terms, eligible):
        wanted = set(terms)
        matches = {}
        for handle in eligible:
            profile = self.documents[handle]
            members = frozenset(part for tag in self.tags[handle] for part in UNIT.findall(tag))
            alias = wanted & members
            direct = sum(unit == profile['group'] or unit == handle for unit in wanted)
            if alias or direct:
                coverage = len(alias)/max(1,len(members))
                matches[handle] = direct * 3 + coverage + len(alias)
        return matches


def rank_fuse(channels, cap):
    ledger = defaultdict(list)
    for label, raw in channels.items():
        ranked = sorted((name for name in raw if raw[name] > 0), key=lambda name: (-raw[name], name))
        for rank, name in enumerate(ranked[:cap], 1):
            ledger[name].append((label, 1.0 / (28 + rank)))
    return {name: (sum(score for _, score in evidence), tuple(lane for lane, _ in evidence))
            for name, evidence in ledger.items()}


def lineage_family(index, known, permitted):
    handled = set()
    depth_map = {}
    for beginning in sorted(known):
        if beginning not in permitted:
            continue
        pending = beginning
        depth = 0
        visited = set()
        while pending in permitted and pending not in visited:
            visited.add(pending)
            sheet = index[pending]['fields']
            depth_map[pending] = max(depth_map.get(pending,0), 1/(1+depth))
            if pending in handled or sheet['relation'] == 'original':
                break
            source = sheet['replaces']
            if source not in permitted:
                break
            parent = index[source]['fields']
            if (parent['part'],parent['volume']) != (sheet['part'],sheet['volume']) or parent['printed_at'] >= sheet['printed_at']:
                break
            pending = source
            depth += 1
        handled.update(visited)
    return depth_map


def domain_lane(postings, intent, candidates):
    volume, division = intent.facts.get('volume'), intent.facts.get('part')
    permitted = postings.eligible(intent.excluded)
    collection = {notice for notice in permitted if (page := postings.documents[notice]['fields'])['volume'] == volume
                  and page['part'] == division}
    return lineage_family(postings.documents,candidates,collection)


def removed_listings(serving_rows, superseded):
    """Rows the rollback took down: superseded revisions the serving edition does not carry."""
    removed = {}
    for old in superseded:
        for ref, row in old.rows.items():
            current = serving_rows.get(ref)
            if current is None or current['revision'] != row['revision']:
                removed[ref] = row
    return removed


def lineage_recovery(intent, serving_rows, pool, eligible, superseded):
    """Recover usable serving pages of the same lineage as rollback-removed pages.

    The query is matched against the taken-down revisions; serving rows in the
    requested volume whose own chain shares a key with the matched lineage are
    recovered. Same-volume rows without that chain evidence are held for review.
    """
    removed = removed_listings(serving_rows, superseded)
    if not removed:
        return (), ()
    gone = Postings(tuple(removed.values()))
    terms = intent.positive
    permitted = gone.eligible(intent.excluded)
    matched = {ref for ref, score in gone.lexical(terms, permitted).items() if score > 0}
    matched.update(ref for ref, score in gone.secondary(terms, permitted).items() if score > 0)
    if not matched:
        return (), ()
    merged = {**serving_rows, **removed}
    family = lineage_family(merged, matched, set(merged))
    domain = (intent.facts.get('volume'), intent.facts.get('part'))
    recovered, review = [], []
    for row in pool:
        ref = row['key']
        page = row['fields']
        if ref not in eligible or (page['volume'], page['part']) != domain:
            continue
        chain = lineage_family(serving_rows, (ref,), set(serving_rows))
        if set(chain) & set(family):
            recovered.append((row, family.get(ref, 0.5)))
        else:
            review.append(row)
    return tuple(recovered), tuple(review)
