"""Roll-call votes from the House Clerk and the Senate.

Both chambers publish one XML file per roll call, with no API key:

* House:  https://clerk.house.gov/evs/{year}/roll{NNN}.xml
* Senate: https://www.senate.gov/legislative/LIS/roll_call_votes/...

- :mod:`parse`  -- XML -> :class:`RollCall` (pure, no I/O)
- :mod:`ingest` -- download, cache, and write to ``roll_calls`` / ``member_votes``
"""
