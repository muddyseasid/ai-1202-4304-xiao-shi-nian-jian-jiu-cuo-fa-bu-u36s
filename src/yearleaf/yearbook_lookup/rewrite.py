import unicodedata
from ..primitives import integer, key, real
from string import ascii_lowercase, digits
import re

from .contracts import Span, normalize_with_offsets, normalized
from ..primitives import Problem


WORDS = re.compile(r'[\u3400-\u9fff]+|[a-z0-9]+(?:[.:-][a-z0-9]+)*|[^\W_\u3400-\u9fff]+', re.UNICODE)
FILLERS = frozenset({'找', '查', '问', '看', '借', '办', '调', '配', '约', '还有呢', '同前', '呢', 'where', 'please'})


def tokens(value):
    return tuple(dict.fromkeys(word.group(0) for word in WORDS.finditer(normalized(value))
                               if word.group(0) not in FILLERS))


from collections import defaultdict


def candidates(content, terms, when, language):
    fixtures = defaultdict(set)
    for term in terms:
        if not term['from'] <= when < term['until']:
            continue
        if term['locale'] not in ('any',language):
            continue
        word = normalized(term['term'])
        if not word:
            continue
        rank = term['priority']*2 + (language!='any' and language==term['locale'])
        fixtures[word].add((normalized(term['target']),rank))
    for surface, decisions in sorted(fixtures.items()):
        beginning = '(?<![0-9a-z])' if surface[0] in ascii_lowercase+digits else ''
        ending = '(?![0-9a-z])' if surface[-1] in ascii_lowercase+digits else ''
        signature = re.compile(beginning+re.escape(surface)+ending)
        for occurrence in signature.finditer(content):
            for word,weight in sorted(decisions):
                yield (*occurrence.span(),word,weight)


def select_matches(options):
    from collections import defaultdict
    by_left = defaultdict(list)
    for candidate in options:
        by_left[candidate[0]].append(candidate)
    order, end = [], 0
    for position, alternatives in sorted(by_left.items()):
        if position < end:
            continue
        chosen = min(alternatives,key=lambda span:(-span[3],-span[1],span[2]))
        order.append(chosen)
        end = chosen[1]
    return order


def expand(raw, aliases, locale, at):
    normalized_text, indexes = normalize_with_offsets(raw)
    segments = [entry.span() for entry in re.finditer(r'(?<![^\s；;,，、])(?:[-!]|排除:)[^\s；;,，、]+',normalized_text)]
    allowed = [idea for idea in candidates(normalized_text,aliases,at,locale)
               if all(idea[1]<=left or right<=idea[0] for left,right in segments)]
    results, replaced = [], []
    previous = 0
    for concept in select_matches(allowed):
        start = indexes[concept[0]][0]
        stop = indexes[concept[1]-1][1]
        if previous > start:
            continue
        results.extend((raw[previous:start], ' '+concept[2]+' '))
        replaced.append(Span(start,stop,raw[start:stop],concept[2],concept[3]))
        previous = stop
    results.append(raw[previous:])
    outgoing = re.sub(r'\s+',' ',''.join(results)).strip()
    if len(outgoing)>640:
        raise Problem('QUERY_EXPANSION_TOO_LARGE')
    return outgoing,tuple(replaced)


def signed_terms(value):
    inclusion, exclusions = {}, {}
    for clause in re.finditer(r'[^\s；;,，、]+',value):
        item = clause[0]
        stripped = item.removeprefix('排除:')
        negative = stripped != item or item[:1] in ('-','!')
        destination = exclusions if negative else inclusion
        for word in tokens(stripped.lstrip('-!') if negative else item):
            destination[word] = None
    return tuple(inclusion),tuple(exclusions)

INLINE_FOCUS = re.compile(r'(?<!\S)卷年=([^，；、,;\s]+)')


def extract_focus(body, facts):
    qualifier = None
    filtered = dict(facts)
    for occurrence in INLINE_FOCUS.finditer(body):
        value = unicodedata.normalize('NFKC',occurrence[1])
        try:
            parsed = integer(int(value), 'volume')
        except (ValueError, OverflowError):
            raise Problem('INVALID_INLINE_VOLUME', 'volume') from None
        if qualifier is not None and qualifier != parsed:
            raise Problem('CONFLICTING_INLINE_VOLUME', 'volume')
        qualifier = parsed
    if qualifier is not None:
        if 'volume' in filtered and filtered['volume'] != qualifier:
            raise Problem('CONFLICTING_INLINE_VOLUME', 'volume')
        filtered['volume'] = qualifier
    masked = INLINE_FOCUS.sub(lambda match: ' '*len(match[0]),body)
    return masked, filtered
