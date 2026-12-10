"""Streamlit dashboard (presentation layer, FR-34).

Pages turn user actions into service calls and show the results. They hold
no SQL and no business rules: every value goes through a service, which
validates it, so the dashboard can be replaced without touching the logic.
"""
