from dataclasses import dataclass

from broadcast.history import PlayedBeat, get_played_beat


@dataclass(frozen=True)
class EligibilityDecision:
    status: str
    provenance: tuple[PlayedBeat, ...] = ()


def evaluate_eligibility(db, assignment, session, seat, attempt_id, evidence):
    if evidence is None:
        return EligibilityDecision('pending')
    identity = (assignment.room, seat, attempt_id, assignment.playback_id)
    if (evidence.room, evidence.seat, evidence.attempt_id, evidence.playback_id) != identity:
        return EligibilityDecision('pending')
    provenance = []
    seen = set()
    for heard in evidence.beats:
        played = get_played_beat(db, heard.played_id)
        if (
            heard.attempt_id != attempt_id
            or heard.played_id in seen
            or played is None
            or (played.room, played.playback_id, played.edition_id)
            != (assignment.room, assignment.playback_id, assignment.brief.edition_id)
            or (played.sequence, played.beat) != (heard.sequence, heard.beat)
        ):
            return EligibilityDecision('pending', tuple(provenance))
        seen.add(heard.played_id)
        provenance.append(played)
    if session.state != 'finished' or evidence.closed_at != session.position:
        return EligibilityDecision('pending', tuple(provenance))
    required = assignment.brief.required_beats
    required_set = set(required)
    projection = tuple(played.beat for played in provenance if played.beat in required_set)
    status = 'complete' if projection == required else 'incomplete'
    return EligibilityDecision(status, tuple(provenance))
