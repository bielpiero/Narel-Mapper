"""Schema round-trip with nested geometry and physical objects, no model needed."""
from models.semantic_models import SemanticMap

def test_empty_map_roundtrip():
    obj=SemanticMap.model_validate({'global_space':{'name':'demo','width':10,'height':10}})
    other=SemanticMap.model_validate(obj.model_dump())
    assert other.model_dump()==obj.model_dump()

def test_nested_rooms_and_objects_roundtrip():
    src={'global_space':{'name':'demo','width':10,'height':10},'rooms':[
        {'name':'room','position_x':1.,'position_y':1.,'width':5.,'height':5.,
         'objects':[{'object_id':'desk','object_class':'desk','navigable':False,
                     'position_x':1.,'position_y':1.,'width':1.2,'height':0.8}],
         'nested_rooms':[{'name':'closet','position_x':2.,'position_y':0.,'width':1.,'height':1.}]}]}
    obj=SemanticMap.model_validate(src)
    assert SemanticMap.model_validate(obj.model_dump()).model_dump()==obj.model_dump()
