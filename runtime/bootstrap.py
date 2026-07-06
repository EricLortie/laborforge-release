"""
Bootstrap: initialize vector store, load content.
"""
from modules.utils import init_vector_store, load_content

def init_system():
    init_vector_store()
    load_content()
    print("[OK] System bootstrapped.")
