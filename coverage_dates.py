"""Calendar-date checks for a policy already identified by a reviewer.

Callers must first determine the correct claim and policy and resolve the
incident to a Pacific/company-local calendar date. This module does not
make coverage or payment decisions.
"""
from datetime import date
from enum import Enum


class CoverageDateResult(str, Enum):
    WITHIN_PERIOD = 'within_period'
    OUTSIDE_PERIOD = 'outside_period'
    MISSING_COVERAGE_DATES = 'missing_coverage_dates'
    MISSING_INCIDENT_DATE = 'missing_incident_date'
    INVALID_PERIOD = 'invalid_period'


def check_coverage_dates(start_date: date | None, end_date: date | None,
                         incident_date: date | None) -> CoverageDateResult:
    """Compare calendar dates inclusively; no time-of-day or timezone guesses.

    A missing policy start or end date must be flagged for refusal under the
    documented rule. Other results need the remaining checks and human review.
    """
    for name, value in (('start_date', start_date), ('end_date', end_date),
                        ('incident_date', incident_date)):
        if value is not None and type(value) is not date:
            raise TypeError(f'{name} must be a calendar date, not a timestamp')
    if start_date is None or end_date is None:
        return CoverageDateResult.MISSING_COVERAGE_DATES
    if start_date > end_date:
        return CoverageDateResult.INVALID_PERIOD
    if incident_date is None:
        return CoverageDateResult.MISSING_INCIDENT_DATE
    if start_date <= incident_date <= end_date:
        return CoverageDateResult.WITHIN_PERIOD
    return CoverageDateResult.OUTSIDE_PERIOD
