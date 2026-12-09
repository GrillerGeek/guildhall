"""Guildhall eval harness: run arms against fixture tasks, score, and chart them.

Scoring reads only the headless stream, an eval-only hook trace and the
finished workspace. It never trusts what an agent says about its own work.
"""

SCHEMA_VERSION = 1
