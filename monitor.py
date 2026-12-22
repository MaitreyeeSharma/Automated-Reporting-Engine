"""``panel serve monitor.py`` entry point; the dashboard lives in ``reporting.dashboard``."""

from reporting.dashboard import build_app

build_app().servable()
