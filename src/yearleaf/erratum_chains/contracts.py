from dataclasses import dataclass, field
from typing import Mapping

from ..primitives import Problem, integer, real, text, words


@dataclass(frozen=True)
class Decision:
    hit: object
    eligible: bool
    reason: str
    value: float = 0.0
    details: Mapping = field(default_factory=dict)

    def alternatives(self):
        return self.hit.row['key'], self.reason


def allow(hit, reason, value, **evidence):
    return Decision(hit, True, reason, value, evidence)


def refuse(hit, reason, **evidence):
    return Decision(hit, False, reason, 0.0, evidence)


@dataclass(frozen=True)
class YearbookLookup:
    volume: int
    part: str
    original_ok: bool

    @classmethod
    def read(cls, values):
        supported = {'locale', 'original_ok', 'part', 'volume'}
        unknown = sorted(values.keys() - supported)
        if unknown:
            raise Problem('UNKNOWN_QUERY_FACT', unknown[0])
        original_ok = values.get('original_ok')
        if type(original_ok) is not bool:
            raise Problem('QUERY_BOOLEAN_REQUIRED', 'original_ok')
        parsed = cls(
            volume=integer(values.get('volume'), 'volume'),
            part=text(values.get('part'), 'part'),
            original_ok=original_ok,
        )
        return parsed
