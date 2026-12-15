"""The demo environment of a shared deployment (Phase 8).

A shared deployment has no login, so it shows its visitors public SEC data that the operator
ingests, plus one read-only demo portfolio. The portfolio holds invented ``DEMO-*`` securities
whose prices FinSight generates (data source ``demo_synthetic``): they are labelled synthetic
wherever they appear and are never attached to a real company or ticker.
"""
