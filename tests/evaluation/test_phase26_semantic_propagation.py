"""Phase 2.6 contract: semantic_outcome must survive LangGraph state typing."""
import ast
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]


def test_langgraph_typed_state_declares_semantic_outcome():
    tree=ast.parse((ROOT/'graph/map_graph.py').read_text(encoding='utf-8-sig'))
    node=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='MapState')
    fields={n.target.id for n in node.body if isinstance(n,ast.AnnAssign) and isinstance(n.target,ast.Name)}
    assert 'semantic_outcome' in fields
    assert 'commit_decision' in fields


def test_runner_never_silently_records_null():
    content=(ROOT/'tests/runners/iros_mapper_runner.py').read_text(encoding='utf-8-sig')
    assert 'lacks semantic_outcome' in content
    assert '"semantic_outcome":result.get("semantic_outcome")' in content


def test_test_runners_infer_repo_from_cwd():
    for rel in ('tests/runners/iros_mapper_runner.py','tests/runners/run_campaign.py','tests/baselines/run_baselines.py'):
        s=(ROOT/rel).read_text(encoding='utf-8-sig')
        assert '--repo' not in s,rel
        assert 'Path.cwd().resolve()' in s,rel
