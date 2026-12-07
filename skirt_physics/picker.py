# SPDX-License-Identifier: GPL-3.0-or-later
"""Viewport picker that only offers bones with a rigid body in the current world."""
import bpy
from bpy.props import BoolProperty
from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Vector
from . import core

_sessions = {}
RADIUS = 15
PASSTHROUGH = {"PASS_THROUGH"}


def contains(region, event):
    return (region.x <= event.mouse_x < region.x + region.width and
            region.y <= event.mouse_y < region.y + region.height)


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


def ordered_edges(count, closed):
    edges = [(i, i + 1) for i in range(count - 1)]
    if closed and count > 2:
        edges.append((count - 1, 0))
    return edges


class ChildChoiceNeeded(Exception):
    def __init__(self, parent, candidates):
        self.parent = parent
        self.candidates = candidates


def ordered_pairs(picks, candidates, closed=False, include_children=False, choices=None):
    chains = [[body] for _, body in picks]
    if include_children:
        choices = choices or {}
        by_bone = {}
        for bone, body in candidates:
            by_bone.setdefault(bone, []).append(body)
        children = {}
        for bone in by_bone:
            parent = bone.parent
            while parent and parent not in by_bone:
                parent = parent.parent
            if parent:
                children.setdefault(parent, []).append(bone)
        used = {bone for bone, _ in picks}
        used_bodies = {body for _, body in picks}
        for (start, _), chain in zip(picks, chains):
            bone = start
            while bone in children:
                options = [(child, body) for child in children[bone] if child not in used
                           for body in by_bone[child] if body not in used_bodies]
                if not options or (bone in choices and choices[bone] is None):
                    break
                if choices.get(bone) in options:
                    bone, body = choices[bone]
                elif len(options) == 1:
                    bone, body = options[0]
                else:
                    raise ChildChoiceNeeded(bone, options)
                used.add(bone)
                used_bodies.add(body)
                chain.append(body)

    edges = ordered_edges(len(chains), closed)
    return [(chains[i][depth], chains[j][depth], None)
            for depth in range(max(map(len, chains), default=0))
            for i,j in edges if depth < min(len(chains[i]), len(chains[j]))]


class SP_OT_viewport_pick(bpy.types.Operator):
    bl_idname = "skirt_physics.viewport_pick"
    bl_label = "Pick Bones in Order"
    bl_options = {"UNDO"}
    closed: BoolProperty(options={"SKIP_SAVE"})
    include_children: BoolProperty(options={"SKIP_SAVE"})

    def label(self, context, zh, en):
        return zh if context.scene.skirt_physics.chinese else en

    @property
    def branch(self):
        return self.pending if self.include_children else None

    def status(self, context):
        if branch := self.branch:
            return self.label(context, f"{branch.parent.name} · 点选高亮的子骨骼 · Tab 切换候选",
                              f"{branch.parent.name} · Pick a highlighted child · Tab cycles candidates")
        if self.include_children and self.choices:
            return self.label(context, "已选好子链 · 确认添加连接 · Backspace 撤销分叉选择",
                              "Child chains ready · Confirm connections · Backspace undoes a branch choice")
        if len(self.picks) < 2:
            return self.label(context, f"点选第 {len(self.picks)+1} 节 · Tab 切换候选 · Esc 取消",
                              f"Click bone {len(self.picks)+1} · Tab cycles candidates · Esc cancels")
        return self.label(context, f"已选 {len(self.picks)} 节 · 继续点选或 Enter 确认 · Backspace 撤销上一步",
                          f"{len(self.picks)} picked · Keep picking or press Enter · Backspace removes last")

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
        self.choices = {}
        self.pending = None
        self.closed = False
        self.include_children = False
        self.hits = []
        self.hover = None
        self.index = 0
        _sessions[self.area_key] = self
        area.header_text_set(self.status(context))
        area.tag_redraw()
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def viewport_region(self, area, event):
        window_region = None
        for region in area.regions:
            if not contains(region, event):
                continue
            if region.type == "WINDOW":
                window_region = region
            elif region.width > 2 and region.height > 2:
                return None
        return window_region

    def refresh(self, area, region, event):
        view = area.spaces.active.region_3d
        if not view:
            self.hits, self.hover = [], None
            return
        cursor = Vector((event.mouse_x - region.x, event.mouse_y - region.y))
        projected = []
        taken_bones = {bone for bone, _ in self.picks}
        taken_bodies = {body for _, body in self.picks}
        candidates = self.branch.candidates if self.branch else self.candidates
        for bone, body in candidates:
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
        if _sessions.get(self.area_key) is not self:
            return
        _sessions.pop(self.area_key, None)
        for area in context.window.screen.areas if context.window else ():
            if area.as_pointer() == self.area_key and area.type == "VIEW_3D":
                area.header_text_set(None)
                area.tag_redraw()
                break

    def cancel(self, context):
        self.finish(context)

    def update_branch(self, context):
        try:
            pairs = ordered_pairs(self.picks, self.candidates, self.closed, self.include_children, self.choices)
        except ChildChoiceNeeded as branch:
            self.pending = branch
            pairs = None
        else:
            self.pending = None
        self.hits, self.hover, self.index = [], None, 0
        if context.area:
            context.area.header_text_set(self.status(context))
            context.area.tag_redraw()
        return pairs

    def choose_branch(self, context, choice):
        branch = self.branch
        if not branch or (choice is not None and choice not in branch.candidates):
            return False
        self.choices[branch.parent] = choice
        self.update_branch(context)
        return True

    def confirm(self, context):
        if len(self.picks) < 2:
            return False
        pairs = self.update_branch(context)
        if pairs is None:
            return False
        try:
            core.append_pairs(context.scene, pairs, grouped=True)
        except (ValueError, RuntimeError) as exc:
            self.report({"ERROR"}, str(exc))
            return False
        state = context.scene.skirt_physics
        state.pick_bones = False
        state.focus_draft = True
        self.finish(context)
        return True

    def modal(self, context, event):
        if _sessions.get(self.area_key) is not self:
            return {"CANCELLED", "PASS_THROUGH"}
        areas = context.window.screen.areas if context.window else ()
        area = next((item for item in areas if item.as_pointer() == self.area_key), None)
        if not area or area.type != "VIEW_3D":
            self.finish(context)
            return {"CANCELLED", "PASS_THROUGH"}
        region = self.viewport_region(area, event)
        if event.type == "ESC" and event.value == "PRESS":
            self.finish(context)
            return {"CANCELLED"}
        if not region:
            if self.hover:
                self.hits, self.hover = [], None
                area.tag_redraw()
            return PASSTHROUGH
        if event.type == "RIGHTMOUSE" and event.value == "PRESS":
            self.finish(context)
            return {"CANCELLED"}
        if event.type == "MOUSEMOVE":
            self.refresh(area, region, event)
            area.tag_redraw()
            return PASSTHROUGH
        elif event.type == "TAB" and event.value == "PRESS" and self.hits:
            self.index = (self.index + 1) % len(self.hits)
            self.hover = self.hits[self.index]
        elif event.type == "BACK_SPACE" and event.value == "PRESS" and self.picks:
            if self.include_children and self.choices:
                self.choices.popitem()
                self.update_branch(context)
            else:
                self.picks.pop()
                self.choices.clear()
                self.pending = None
            self.refresh(area, region, event)
        elif event.type == "LEFTMOUSE" and event.value == "PRESS":
            self.refresh(area, region, event)
            if not self.hover:
                return PASSTHROUGH
            if self.branch:
                self.choose_branch(context, self.hover)
            else:
                self.picks.append(self.hover)
                self.pending = None
                self.choices.clear()
                self.hover = None
                self.hits = []
        elif event.type in {"RET", "NUMPAD_ENTER"} and event.value == "PRESS":
            if self.confirm(context):
                return {"FINISHED"}
        else:
            return PASSTHROUGH
        area.header_text_set(self.status(context))
        area.tag_redraw()
        return {"RUNNING_MODAL"}
