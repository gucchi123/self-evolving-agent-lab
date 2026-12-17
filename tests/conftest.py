import os
import sys

KIT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if KIT_ROOT not in sys.path:
    sys.path.insert(0, KIT_ROOT)
