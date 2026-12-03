from .contracts import LiveEvent
from .fold import fold
from ..primitives import Problem, decode, integer, key, moment, real, stable


def validate(event):
    data = event.values
    kind = event.kind
    if kind == 'exposure':
        key(data.get('receipt'), 'receipt')
        key(data.get('arm'), 'arm')
        real(data.get('propensity'), 'propensity', 0.01, 1)
    elif kind == 'outcome':
        key(data.get('receipt'), 'receipt')
        if type(data.get('success')) is not bool:
            raise Problem('BOOLEAN_REQUIRED', 'success')
    elif kind == 'reservation':
        left = integer(data.get('opens'), 'opens')
        right = integer(data.get('closes'), 'closes')
        if right <= left:
            raise Problem('EMPTY_RESERVATION')
        key(data.get('request'), 'request')
    elif kind == 'reading':
        key(data.get('schema'), 'schema')
    return event


class Reporter:
    def __init__(self, db, identity):
        self.db = db
        self.note = identity

    def existing(self):
        query = 'SELECT target,revision,event_type,observed_at,report,sequence FROM service_events WHERE event_id = ?'
        result = self.db.execute(query,(self.note.event,)).fetchone()
        if result:
            check = (*self.values()[1:5],stable(self.note.values))
            if tuple(result)[:-1] != check:
                raise Problem('EVENT_ID_CONFLICT','event',409)
        return None if result is None else result['sequence']

    def values(self):
        event = self.note
        return (event.event,event.target,event.revision,event.kind,event.at,stable(event.values))

    def accept(self, current):
        revision = current.get(self.note.target)
        if revision is None:
            raise Problem('EVENT_TARGET_MISSING','target',404)
        if self.note.revision != revision['revision']:
            raise Problem('STALE_EVENT_REVISION','revision',409)
        verify_transition(self.db,self.note,revision)
        command = 'INSERT INTO service_events(event_id,target,revision,event_type,observed_at,report) VALUES (?,?,?,?,?,?)'
        return self.db.execute(command,self.values()).lastrowid


def write(connection, document, edition):
    report = validate(LiveEvent.parse(document))
    timeline = Reporter(connection,report)
    prior = timeline.existing()
    created = prior is None
    sequence = timeline.accept(edition.rows) if created else prior
    return {'event':report.event,'sequence':sequence,'replayed':not created}


def snapshot(connection, edition, at):
    return fold(connection, edition, at, max(at,moment()))




def verify_transition(connection, event, listing):
    """Apply archive withdrawal checks before appending an observation."""
    if event.kind == 'resume':
        cutoff = connection.execute("""SELECT MAX(observed_at) FROM service_events
            WHERE target=? AND event_type IN ('block','resume')""",(event.target,)).fetchone()[0]
        if cutoff is not None and event.at <= cutoff:
            raise Problem('STALE_RESUME','at',409)

    if event.kind == 'access':
        granted = set(event.values['roles'])
        known = set(listing['audience'])
        if 'all' not in known and (granted - known):
            raise Problem('EVENT_CANNOT_EXPAND_PUBLISHED_SCOPE','roles',409)
    if event.kind in ('block','access'):
        most_recent = connection.execute("""SELECT observed_at FROM service_events
           WHERE target=? AND event_type=? ORDER BY observed_at DESC,sequence DESC LIMIT 1""",
           (event.target,event.kind)).fetchone()
        if most_recent is not None and most_recent['observed_at'] > event.at:
            raise Problem('STALE_' + ('ACCESS_CHANGE' if event.kind=='access' else 'SERVICE_STOP'),'at',409)
