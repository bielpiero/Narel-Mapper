"""Prevent a paired offline policy replay being misreported as a complete LLM baseline."""
from pathlib import Path

def test_paired_replay_is_labeled_policy_ablation():
    path=Path(__file__).resolve().parents[1]/'runners'/'iros_replay_ablation.py'
    if path.exists():
        s=path.read_text(encoding='utf-8').lower()
        if 'b0_schema_only_commit' in s:
            assert 'same captured candidate' in s or 'same candidate' in s
            assert 'not a whole-dialogue baseline' in s or 'not end-to-end' in s
