"""Offline regression tests for explicit local edits and M6 failure modes."""
from copy import deepcopy
import unittest
from services.grounded_edit_integrity import grounded_edit, unique_room


def base():
    return dict(global_space={'name':'Escuela','width':36,'height':30},
                rooms=[{'name':'biblioteca','position_x':3,'position_y':9,'width':7,'height':6,
                        'orientation':0,'objects':[],'nested_rooms':[], 'spatial_relation':{'reference_room':'vestíbulo','direction':'north','gap':0}},
                       {'name':'aula','position_x':11,'position_y':3,'width':6,'height':6,'orientation':0,'objects':[],'nested_rooms':[],
                        'spatial_relation':{'reference_room':'vestíbulo','direction':'east','gap':0}},
                       {'name':'despacho','position_x':23,'position_y':5,'width':5,'height':5,'objects':[], 'nested_rooms':[], 'spatial_relation':None}],
                connections=[{'origin_room':'biblioteca','destination_room':'aula','connection_type':'door','width':1,'wall_position':'east','wall_offset':2}],
                pending_rooms=[],pending_connections=[],blocked_connections=[])


class GroundedEdits(unittest.TestCase):
    def test_create_nested_only_in_requested_parent(self):
        previous=base(); malformed=deepcopy(previous)
        malformed['rooms'][0]['nested_rooms']=[{'name':'zona de archivo'}]
        malformed['rooms'][1]['nested_rooms']=[{'name':'zona de archivo'}]
        out,info=grounded_edit(previous,malformed,'Dentro de la biblioteca, crea una zona de archivo de 2 por 2 metros con posición local (1,1).')
        self.assertEqual(info['status'],'applied')
        self.assertEqual(len([r for r in out['rooms'][0]['nested_rooms'] if r['name']=='zona de archivo']),1)
        self.assertEqual(out['rooms'][1]['nested_rooms'],[])
        self.assertEqual(previous['rooms'][0]['nested_rooms'],[])

    def test_create_table_preserve_geometry_and_relations(self):
        previous=base(); malformed=deepcopy(previous)
        malformed['rooms'][1]['spatial_relation']=None
        out,info=grounded_edit(previous,malformed,'Añade una mesa de 2 por 1 metros en el aula, con posición local (1,2).')
        self.assertEqual(info['status'],'applied')
        self.assertEqual(out['rooms'][1]['objects'][0]['position_y'],2)
        self.assertEqual(out['rooms'][1]['spatial_relation'],previous['rooms'][1]['spatial_relation'])
        self.assertEqual(out['connections'],previous['connections'])

    def test_resize_nested_without_reconstructing_map(self):
        before=base(); before,_=grounded_edit(before,{},'Dentro de la biblioteca, crea una zona de archivo de 2 por 2 metros con posición local (1,1).')
        corrupted=deepcopy(before); corrupted['rooms']=corrupted['rooms']*20
        out,info=grounded_edit(before,corrupted,'Cambia la zona de archivo de la biblioteca para que mida 3 por 2 metros; conserva su posición local (1,1).')
        self.assertEqual(info['status'],'applied')
        self.assertEqual(len(out['rooms']),3)
        self.assertEqual(unique_room(out,'zona de archivo')['width'],3)
        self.assertEqual(unique_room(out,'zona de archivo')['position_x'],1)
        self.assertEqual(out['connections'],before['connections'])

    def test_add_room_without_dropping_global_space(self):
        before=base(); broken=dict(global_space=None,rooms=before['rooms'][:-1],connections=[])
        out,info=grounded_edit(before,broken,'Añade una sala de orientación de 5 por 4 metros en (14,19).')
        self.assertEqual(info['status'],'applied')
        self.assertEqual(out['global_space'],before['global_space'])
        self.assertEqual(len(out['rooms']),4)
        self.assertEqual(unique_room(out,'sala de orientación')['position_x'],14)

    def test_add_object_prefix_and_preservation(self):
        before=base(); broken=dict(global_space=None,rooms=[])
        out,info=grounded_edit(before,broken,'Conserva las posiciones de biblioteca, aula y vestíbulo. Añade un objeto tipo mesa de 1 por 1 metros en el despacho, en posición local (2,2).')
        self.assertEqual(info['status'],'applied')
        self.assertEqual(unique_room(out,'despacho')['objects'][0]['width'],1)
        self.assertEqual(out['connections'],before['connections'])

    def test_unsupported_request_keeps_llm_candidate(self):
        previous=base(); candidate={'sentinel':True}
        out,diag=grounded_edit(previous,candidate,'Añade una mesa donde te parezca.')
        self.assertEqual(diag['status'],'not_applicable')
        self.assertEqual(out,candidate)

    def test_impossible_footprint_remains_for_guard(self):
        previous=base();candidate={'sentinel':True}
        out,info=grounded_edit(previous,candidate,'Añade una mesa de 20 por 20 metros en el aula, con posición local (1,2).')
        self.assertEqual(info['status'],'unresolved')
        self.assertEqual(out,candidate)


if __name__=='__main__':unittest.main()
