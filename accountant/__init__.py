"""Accountant App – lokal avläsning, kontering och Excel-export."""
__version__ = "0.1.0"

import sys

if sys.platform == "win32":
    # OCR-motorn behöver Visual C++-biblioteken. De följer med paketet msvc-runtime, som lägger dem i miljöns rot,
    # så att datorn inte behöver ha dem installerade. Varningen gäller bara att de saknas i Windows egen mapp.
    import os
    import warnings
    os.add_dll_directory(sys.prefix)
    warnings.filterwarnings("ignore", message="Please install the 2019 Visual C")
