# SPDX-License-Identifier: GPL-3.0-or-later
"""Viewport picker that only offers bones with a rigid body in the current world."""
import bpy
from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Vector
from . import core

_sessions = {}
RADIUS = 15


def current(context):
    area = context.area
    return _sessions.get(area.as_pointer()) if area else None


def clear():
    _sessions.clear()


def distance_to_segment(cursor, head, tail):
    edge = tail - head
    if edge.length_squared == 0:
        return (cursor - head).length
    t = max(0, min(1, (cursor - head).dot(edge) / edge.length_squared))
    return (cursor - (head + t * edge)).length


def nearby(cursor, projected, radius=RADIUS):
    """Sort visible candidates by screen distance, then by view depth and name."""
    ranked = []
    for bone, body, head, tail, depth in projected:
        gap = distance_to_segment(cursor, head, tail)
        if gap <= radius:
            ranked.append((gap, depth, bone.name, body.name, bone, body))
    ranked.sort(key=lambda item: item[:4])
    return [(row[4], row[5]) for row in ranked]


def rig_from_selection(context):
    obj = context.object
    while obj:
        if obj.type == "ARMATURE":
            return obj
        rigs = [child for child in obj.children if child.type == "ARMATURE"]
        if len(rigs) == 1:
            return rigs[0]
        obj = obj.parent
    return None


def eligible(scene, rig):
    bones = [b for b in rig.pose.bones if not b.bone.hide and not b.bone.hide_select]
    return [(bone, body) for bone, bodies in zip(bones, core.bone_bodies(scene, rig, bones))
            for body in bodies]


def collection_scope(rig, state):
    if not state.limit_collection:
        return ""
    if state.pick_collection:
        return state.pick_collection
    collections = rig.data.collections_all
    for name in ("q", "skirt", "裙摆", "裙", "スカート"):
        for collection in collections:
            if collection.name.casefold() == name:
                return collection.name
    return ""


def scoped_candidates(scene, rig, state):
    scope = collection_scope(rig, state)
    pairs = eligible(scene, rig)
    if scope:
        pairs = [(bone, body) for bone, body in pairs
                 if any(collection.name == scope for collection in bone.bone.collections)]
    return pairs


class SP_OT_viewport_pick(bpy.types.Operator):
    bl_idname = "skirt_physics.viewport_pick"
    bl_label = "Pick Rigged Bones"
    bl_options = {"UNDO"}

    def label(self, context, zh, en):
        return zh if context.scene.skirt_physics.chinese else en

    def status(self, context):
        if len(self.picks) == 2:
            return self.label(context, "已选两端 · Enter 确认 · Esc 取消",
                              "Two ends picked · Enter confirm · Esc cancel")
        return self.label(context, f"点选第 {len(self.picks)+1} 节 · Tab 切换重叠候选 · Esc 取消",
                          f"Click bone {len(self.picks)+1} · Tab cycles overlapping candidates · Esc cancels")

    def invoke(self, context, event):
        area = context.area
        if not area or area.type != "VIEW_3D" or current(context):
            return {"CANCELLED"}
        self.rig = rig_from_selection(context)
        if self.rig is None:
            self.report({"ERROR"}, self.label(context, "请先选中角色骨架或模型。",
                                              "Select the character rig or mesh first."))
            return {"CANCELLED"}
        self.candidates = scoped_candidates(context.scene, self.rig, context.scene.skirt_physics)
        if not self.candidates:
            self.report({"ERROR"}, self.label(context, "拾取范围内没有可用刚体，请检查骨骼集合或构建物理。",
                                              "No rigid bodies in the pick scope. Check the bone collection or build physics."))
            return {"CANCELLED"}
        self.area_key = area.as_pointer()
        self.picks = []
        self.hits = []
        self.hover = None
        self.index = 0
        _sessions[self.area_key] = self
        area.header_text_set(self.status(context))
        area.tag_redraw()
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def refresh(self, area, event):
        region = next((r for r in area.regions if r.type == "WINDOW"), None)
        view = area.spaces.active.region_3d
        if not region or not view:
            self.hits, self.hover = [], None
            return
        cursor = Vector((event.mouse_x - region.x, event.mouse_y - region.y))
        over_sidebar = any(r.type == "UI" and r.width > 2 and
                           r.x <= event.mouse_x < r.x + r.width and r.y <= event.mouse_y < r.y + r.height
                           for r in area.regions)
        if over_sidebar or not (0 <= cursor.x < region.width and 0 <= cursor.y < region.height):
            self.hits, self.hover = [], None
            return
        projected = []
        taken_bones = {bone for bone, _ in self.picks}
        taken_bodies = {body for _, body in self.picks}
        for bone, body in self.candidates:
            if bone in taken_bones or body in taken_bodies:
                continue
            head, tail = (self.rig.matrix_world @ v for v in (bone.head, bone.tail))
            p = location_3d_to_region_2d(region, view, head)
            q = location_3d_to_region_2d(region, view, tail)
            if p is not None and q is not None:
                depth = -(view.view_matrix @ ((head + tail) * .5)).z
                projected.append((bone, body, p, q, depth))
        previous = self.hover if self.index else None
        self.hits = nearby(cursor, projected)
        self.index = self.hits.index(previous) if previous in self.hits else 0
        self.hover = self.hits[self.index] if self.hits else None

    def finish(self, context):
        _sessions.pop(self.area_key, None)
        if area := context.area:
            if area.as_pointer() == self.area_key:
                area.header_text_set(None)
                area.tag_redraw()

    def cancel(self, context):
        self.finish(context)

    def modal(self, context, event):
        area = context.area
        if not area or area.as_pointer() != self.area_key:
            self.finish(context)
            return {"CANCELLED"}
        if event.type in {"ESC", "RIGHTMOUSE"} and event.value == "PRESS":
            self.finish(context)
            return {"CANCELLED"}
        if event.type == "MOUSEMOVE" and len(self.picks) < 2:
            self.refresh(area, event)
        elif event.type == "TAB" and event.value == "PRESS" and self.hits and len(self.picks) < 2:
            self.index = (self.index + 1) % len(self.hits)
            self.hover = self.hits[self.index]
        elif event.type == "LEFTMOUSE" and event.value == "PRESS" and self.hover and len(self.picks) < 2:
            self.picks.append(self.hover)
            self.hover = None
            self.hits = []
        elif event.type in {"RET", "NUMPAD_ENTER"} and event.value == "PRESS" and len(self.picks) == 2:
            try:
                a, b = (body for _, body in self.picks)
                core.append_pairs(context.scene, [(a, b, None)])
                state = context.scene.skirt_physics
                state.pick_bones = False
                state.focus_draft = True
            except (ValueError, RuntimeError) as exc:
                self.report({"ERROR"}, str(exc))
                self.finish(context)
                return {"CANCELLED"}
            self.finish(context)
            return {"FINISHED"}
        elif event.type not in {"LEFTMOUSE", "RET", "NUMPAD_ENTER", "TAB"}:
            return {"PASS_THROUGH"}
        area.header_text_set(self.status(context))
        area.tag_redraw()
        return {"RUNNING_MODAL"}
