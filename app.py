#!/usr/bin/env python
"""Entry point for running the Urban Observatory Streamlit dashboard."""

import sys
from pathlib import Path

# Add src to path
src_path = Path(__file__).parent / "src"
sys.path.insert(0, str(src_path.parent))

from src.visualization.streamlit_app import run_dashboard

if __name__ == "__main__":
    run_dashboard()
