#!/usr/bin/env python3
"""Repository-root launcher for the Chaddi Fun Bank application."""
import os
import runpy
import sys

BASE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "System-1")
os.chdir(BASE_DIR)
sys.path.insert(0, BASE_DIR)
runpy.run_path(os.path.join(BASE_DIR, "run.py"), run_name="__main__")
