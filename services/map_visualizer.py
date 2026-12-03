"""NAREL-Mapper floor-plan renderer with an external entity catalog.

This file keeps the public API of services.map_visualizer:
    generate_floor_plan(semantic_map, dpi=100, figsize=(12, 10))
    export_floor_plan(fig, file_path, format='png')

Coordinates of objects are interpreted as LOCAL SOUTH-WEST CORNERS, matching
SemanticMap and the stress-test protocol. Room and object labels are moved to
an independent right-hand catalog, preserving geometry without text collisions.
"""

from __future__ import annotations

from typing import Tuple
import matplotlib.pyplot as plt
import matplotlib.patches as patches
import matplotlib.ticker as ticker
from matplotlib.figure import Figure
from models.semantic_models import SemanticMap, Room, RoboticObject, Connection

COLOR_ROOM_FILL = '#E8F4F8'
COLOR_ROOM_BORDER = '#2C3E50'
COLOR_OBJECT_NAVIGABLE = '#A8E6CF'
COLOR_OBJECT_NON_NAVIGABLE = '#B0C7D3'
COLOR_CONNECTION = '#C94D47'
COLOR_TEXT = '#2C3E50'
COLOR_GLOBAL_SPACE_BORDER = '#1A1A2E'
COLOR_GLOBAL_SPACE_FILL = '#F5F5F0'


def _iter_absolute_rooms(rooms: list[Room], offset_x: float = 0., offset_y: float = 0., depth: int = 0):
    for room in rooms:
        abs_x = offset_x + room.position_x
        abs_y = offset_y + room.position_y
        yield room, abs_x, abs_y, depth
        yield from _iter_absolute_rooms(room.nested_rooms, abs_x, abs_y, depth + 1)


def _draw_connection(ax, connection: Connection, absolute_rooms: dict):
    found = absolute_rooms.get(connection.origin_room)
    if not found:
        return
    room, rx, ry = found
    offset = connection.wall_offset
    if connection.wall_position == 'north':
        x, y = rx + (offset if offset is not None else room.width/2), ry + room.height
        dx, dy = connection.width, 0
    elif connection.wall_position == 'south':
        x, y = rx + (offset if offset is not None else room.width/2), ry
        dx, dy = connection.width, 0
    elif connection.wall_position == 'east':
        x, y = rx + room.width, ry + (offset if offset is not None else room.height/2)
        dx, dy = 0, connection.width
    elif connection.wall_position == 'west':
        x, y = rx, ry + (offset if offset is not None else room.height/2)
        dx, dy = 0, connection.width
    else:
        return
    ax.plot([x-dx/2, x+dx/2], [y-dy/2, y+dy/2], color=COLOR_CONNECTION,
            linewidth=4, solid_capstyle='round', zorder=6)


def _text_catalog(ax, items: list[tuple[str,str]], pending_names: list[str]):
    ax.axis('off')
    rooms = [r for r in items if r[0].startswith('R')]
    objects = [r for r in items if r[0].startswith('O')]
    # Favor a readable legend with no overlap for ordinary indoor maps.
    total_rows = len(rooms) + len(objects) + (2 if pending_names else 0) + 3
    step = min(0.034, 0.91 / max(total_rows, 1))
    fontsize = 8.2 if total_rows <= 31 else 7.2
    y = .987
    ax.text(.02, y, 'ROOMS', transform=ax.transAxes, ha='left', va='top',
            weight='bold', color=COLOR_TEXT, fontsize=11)
    y -= step * 1.45
    for code, label in rooms:
        ax.text(.02, y, f'{code}  {label}', transform=ax.transAxes, ha='left', va='top',
                fontsize=fontsize, color=COLOR_TEXT)
        y -= step
    y -= step * .7
    ax.text(.02, y, 'OBJECTS', transform=ax.transAxes, ha='left', va='top',
            weight='bold', color=COLOR_TEXT, fontsize=11)
    y -= step * 1.45
    for code, label in objects:
        ax.text(.02, y, f'{code}  {label}', transform=ax.transAxes, ha='left', va='top',
                fontsize=fontsize, color=COLOR_TEXT)
        y -= step
    if pending_names:
        y -= step * .7
        ax.text(.02, y, 'PENDING: ' + ', '.join(pending_names),
                transform=ax.transAxes, ha='left', va='top', fontsize=fontsize,
                color='#955e17', wrap=True)


def generate_floor_plan(semantic_map: SemanticMap, dpi: int = 100,
                        figsize: Tuple[int, int] = (12, 10)) -> Figure:
    """Plot exact geometry with room/object IDs; full names appear in side catalog."""
    fig = plt.figure(figsize=figsize, dpi=dpi)
    layout = fig.add_gridspec(1, 2, width_ratios=(2.65, 1.), wspace=.06)
    ax, catalog = fig.add_subplot(layout[0]), fig.add_subplot(layout[1])
    ax.set_aspect('equal')
    ax.xaxis.set_major_locator(ticker.MultipleLocator(1))
    ax.yaxis.set_major_locator(ticker.MultipleLocator(1))
    ax.grid(which='major', color='#999999', linestyle='-', linewidth=.6, alpha=.28)
    ax.set_axisbelow(True)
    space = semantic_map.global_space
    title = space.name if space else 'Semantic Map'
    ax.set_title(f'NAREL-Mapper: {title}', fontsize=12, pad=12)
    ax.set_xlabel('X (m)')
    ax.set_ylabel('Y (m)')
    if space:
        ax.add_patch(patches.Rectangle((0, 0), space.width, space.height, linewidth=1.8,
                     edgecolor=COLOR_GLOBAL_SPACE_BORDER, facecolor=COLOR_GLOBAL_SPACE_FILL,
                     linestyle='--', zorder=1))

    room_codes = {}
    catalog_items = []
    absolute_rooms = list(_iter_absolute_rooms(semantic_map.rooms))
    lookup = {room.name: (room, x, y) for room, x, y, _ in absolute_rooms}
    for i, (room, x, y, depth) in enumerate(absolute_rooms, 1):
        code = f'R{i:02d}'
        room_codes[room.name] = code
        ax.add_patch(patches.Rectangle((x, y), room.width, room.height,
                     linewidth=1.5 if depth == 0 else 1.2,
                     edgecolor=COLOR_ROOM_BORDER if depth == 0 else '#527b97',
                     facecolor=COLOR_ROOM_FILL if depth == 0 else '#deebf3',
                     alpha=.86, zorder=2 + depth))
        ax.text(x + min(.13, room.width*.08), y + room.height - min(.13, room.height*.12),
                code, fontsize=8.5, fontweight='bold', ha='left', va='top', zorder=8,
                bbox={'facecolor':'white', 'edgecolor':'none', 'alpha':.92, 'pad':1.2})
        catalog_items.append((code, f'{room.name} ({room.width:g} × {room.height:g} m)'))

    object_no = 0
    for room, rx, ry, depth in absolute_rooms:
        for obj in room.objects:
            object_no += 1
            code = f'O{object_no:02d}'
            ox = rx + obj.position_x
            oy = ry + obj.position_y
            color = COLOR_OBJECT_NAVIGABLE if obj.navigable else COLOR_OBJECT_NON_NAVIGABLE
            if obj.shape == 'circle':
                # Local object coordinates refer to the south-west of its footprint.
                patch = patches.Ellipse((ox + obj.width/2, oy + obj.height/2),
                                        obj.width, obj.height,
                                        linewidth=1, edgecolor=COLOR_TEXT,
                                        facecolor=color, alpha=.92, zorder=4)
            else:
                patch = patches.Rectangle((ox, oy), obj.width, obj.height,
                                          linewidth=1, edgecolor=COLOR_TEXT,
                                          facecolor=color, alpha=.92, zorder=4)
            ax.add_patch(patch)
            ax.text(ox + obj.width/2, oy + obj.height/2, code, ha='center', va='center',
                    fontsize=6.7, fontweight='bold', color=COLOR_TEXT,
                    clip_on=True, zorder=5)
            catalog_items.append((code, f'{obj.object_id} [{room_codes[room.name]}]'))

    for connection in semantic_map.connections:
        _draw_connection(ax, connection, lookup)
    if space:
        ax.set_xlim(-.45, space.width + .45)
        ax.set_ylim(-.45, space.height + .45)
    elif absolute_rooms:
        xmax = max(x + room.width for room, x, _, _ in absolute_rooms)
        ymax = max(y + room.height for room, _, y, _ in absolute_rooms)
        ax.set_xlim(-.45, xmax + .45)
        ax.set_ylim(-.45, ymax + .45)
    else:
        ax.set_xlim(-1, 10)
        ax.set_ylim(-1, 10)

    pending = [p.name for p in (semantic_map.pending_rooms or [])]
    _text_catalog(catalog, catalog_items, pending)
    fig.subplots_adjust(left=.065, right=.985, bottom=.08, top=.93)
    return fig


def export_floor_plan(fig: Figure, file_path: str, format: str = 'png'):
    fig.savefig(f'{file_path}.{format}', dpi=300, bbox_inches='tight', facecolor='white')
