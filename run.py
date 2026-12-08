"""Run a validated experiment config: python run.py --config configs/<id>.yaml"""

import sys

from mlsec_planner.experiments.cli import main

if __name__ == "__main__":
    sys.exit(main())
