from dataclasses import dataclass

from lesson.wire import Problem, text


@dataclass(frozen=True)
class LessonRoster:
    seats: tuple[str, str]


def build_roster(seats) -> LessonRoster:
    if len(seats) != 2:
        raise Problem(400, 'expected_two_seats')
    first = text({'seat': seats[0]}, 'seat')
    second = text({'seat': seats[1]}, 'seat')
    if first == second:
        raise Problem(400, 'duplicate_seat')
    return LessonRoster((first, second))


def contains_seat(roster: LessonRoster, seat: str) -> bool:
    return seat in roster.seats
