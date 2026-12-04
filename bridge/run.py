#!/usr/bin/env python3
"""Entry point the panel executes: ``python3 -I /usr/lib/airdriver-cz/run.py ...``.

``-I`` keeps the user's environment and site-packages out of a process that
may be running as root, which also drops this file's directory from sys.path,
so it is put back here explicitly. Everything imported lives beside this file
in a root-owned directory: the bridge and the vendored AirDriver engine.
"""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from airdriver_cz.cli import main  # noqa: E402

sys.exit(main())
