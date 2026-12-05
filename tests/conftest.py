"""Shared pytest setup for relocated tests; markers are assigned from folders."""
from pathlib import Path
import sys
import pytest
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))

def pytest_collection_modifyitems(items):
    for item in items:
        p=Path(str(item.path))
        parts=set(p.parts)
        for name in ('unit','integration','regression','robustness','scalability','evaluation'):
            if name in parts:
                item.add_marker(getattr(pytest.mark,name))
        if 'llm_live' in parts:
            item.add_marker(pytest.mark.llm)
            item.add_marker(pytest.mark.slow)
