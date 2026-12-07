# SPDX-License-Identifier: GPL-3.0-or-later
"""Skirt Physics interface. English is the default; Simplified Chinese is available in the panel."""
from collections import Counter
from fnmatch import fnmatchcase

import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty,
                       IntProperty, PointerProperty, StringProperty)
from mathutils import Vector
from . import core, picker

handle=None
TARGET_KINDS=[
    ("BODY","Existing body / 已有刚体",""),
    ("GROUND","Static box / 静态盒形代理",""),
    ("GROUP","Connection group / 连接组",""),
]


def text(context,zh,en):
    return zh if context.scene.skirt_physics.chinese else en


def redraw(self, context):
    if context.screen:
        for area in context.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def focus_picker(self, context):
    self.focus_draft = False
    redraw(self, context)


def focus_row(self, context):
    self.focus_draft = True
    redraw(self, context)


def pick_joint_only(self, obj):
    constraint = obj.rigid_body_constraint
    return bool(constraint and constraint.object1 and constraint.object2 and not obj.get(core.TAG))


def pick_body_only(self, obj):
    return bool(obj.rigid_body and not obj.get(core.TAG))


def pose_selection(context):
    rig = context.object
    if context.mode != "POSE" or not rig or rig.type != "ARMATURE":
        return None, []
    return rig, list(context.selected_pose_bones or [])


def enter_bone_pick(context):
    rig = context.object
    while rig and rig.type != "ARMATURE":
        rig = rig.parent
    if rig is None:
        core.error("请先选中角色骨架。", "Select the character armature first.")
    if context.mode not in {"OBJECT", "POSE"}:
        core.error("请先退出当前编辑模式。", "Leave the current editing mode first.")
    if context.mode != "POSE":
        rig.select_set(True)
        context.view_layer.objects.active = rig
        bpy.ops.object.mode_set(mode="POSE")
    p = context.scene.skirt_physics
    p.pick_bones = True
    p.show_pickers = False
    p.focus_draft = False


class SP_Group(bpy.types.PropertyGroup):
    expanded: BoolProperty()


class SP_Pair(bpy.types.PropertyGroup):
    a: PointerProperty(type=bpy.types.Object)
    b: PointerProperty(type=bpy.types.Object)
    joint: PointerProperty(type=bpy.types.Object)
    groups: CollectionProperty(type=SP_Group)
    enabled: BoolProperty(default=True)
    plates: BoolProperty(default=True)
    extend: FloatProperty(default=.01,min=0,precision=3)
    compress: FloatProperty(default=.005,min=0,precision=3)
    slip: FloatProperty(default=.01,min=0,precision=3)
    limit_twist: BoolProperty()
    twist: FloatProperty(default=.35,min=0,max=3.141593,subtype="ANGLE")
    spring: FloatProperty(default=20,min=0)
    damping: FloatProperty(default=.5,min=0,max=1)
    edit_limit: BoolProperty()
    axis: EnumProperty(items=[(a,a.upper(),"") for a in "xyz"])
    coverage: FloatProperty(default=.54,min=.2,max=1,subtype="FACTOR")
    height: FloatProperty(default=.042,min=.001,precision=3)
    thickness: FloatProperty(default=.008,min=.001,precision=3)
    offset: FloatProperty(default=.01,min=0,precision=3)
    margin: FloatProperty(default=.001,min=0,precision=3)


class SP_Object(bpy.types.PropertyGroup):
    obj: PointerProperty(type=bpy.types.Object)


class SP_Target(bpy.types.PropertyGroup):
    obj: PointerProperty(type=bpy.types.Object)
    group: StringProperty()
    target_group: StringProperty()
    kind: EnumProperty(items=TARGET_KINDS)
    ensure: BoolProperty()


class SP_Backup(bpy.types.PropertyGroup):
    obj: PointerProperty(type=bpy.types.Object)
    payload: StringProperty()


class SP_State(bpy.types.PropertyGroup):
    chinese: BoolProperty(name="简体中文",default=False)
    groups: CollectionProperty(type=SP_Group)
    ungrouped_expanded: BoolProperty(default=True)
    pairs: CollectionProperty(type=SP_Pair)
    pair_index: IntProperty(update=focus_row)
    focus_draft: BoolProperty()
    a_chain: CollectionProperty(type=SP_Object)
    b_chain: CollectionProperty(type=SP_Object)
    targets: CollectionProperty(type=SP_Target)
    target_index: IntProperty()
    pick_a: PointerProperty(type=bpy.types.Object,poll=pick_body_only,update=focus_picker)
    pick_b: PointerProperty(type=bpy.types.Object,poll=pick_body_only,update=focus_picker)
    pick_joint: PointerProperty(type=bpy.types.Object,poll=pick_joint_only,update=focus_picker)
    pick_bones: BoolProperty(update=redraw)
    limit_collection: BoolProperty(default=True)
    pick_collection: StringProperty()
    show_pickers: BoolProperty()
    focus: BoolProperty(default=True,update=redraw)
    tune_response: BoolProperty()
    friction: FloatProperty(default=.5,min=0,max=1)
    bounce: FloatProperty(default=0,min=0,max=1)
    pick_target: PointerProperty(type=bpy.types.Object)
    pick_group: StringProperty()
    pick_target_group: StringProperty()
    kind: EnumProperty(items=TARGET_KINDS)
    ensure: BoolProperty()
    preview: BoolProperty()
    advanced: BoolProperty()
    backups: CollectionProperty(type=SP_Backup)
    applied: StringProperty()


class SP_OT_action(bpy.types.Operator):
    bl_idname="skirt_physics.action"
    bl_label="Skirt Physics"
    bl_options={"UNDO"}
    action: StringProperty()
    object_name: StringProperty()
    slot: IntProperty(min=0,max=1)
    branch_index: IntProperty(default=-1,min=-1)

    def execute(self,context):
        p=context.scene.skirt_physics
        scene=context.scene
        action=self.action
        t=lambda zh,en:text(context,zh,en)
        try:
            if action=="CONFIRM_PICK":
                session=picker.current(context)
                if not session or not session.confirm(context):
                    return {"CANCELLED"}
            elif action=="CHOOSE_CHILD":
                session=picker.current(context)
                branch=session.branch if session else None
                if not branch or self.branch_index>=len(branch.candidates):
                    return {"CANCELLED"}
                choice=branch.candidates[self.branch_index] if self.branch_index>=0 else None
                session.choose_branch(context,choice)
                return {"CANCELLED"}
            elif action=="CANCEL_PICK":
                session=picker.current(context)
                if session:
                    session.finish(context)
            elif action=="POSE":
                enter_bone_pick(context)
            elif action=="CANDIDATE":
                obj=bpy.data.objects.get(self.object_name)
                if not obj or not pick_body_only(p,obj):
                    core.error("候选刚体已不存在。","The candidate body is no longer available.")
                setattr(p,("pick_a","pick_b")[self.slot],obj)
                p.show_pickers=True

            elif action in {"PAIR","PICK"}:
                a,b=core.selected_bodies(context) if action=="PAIR" else (p.pick_a,p.pick_b)
                core.append_pairs(scene,[(a,b,None)])
            elif action in {"A","B"}:
                objects=core.selected_bodies(context,True)
                chain=p.a_chain if action=="A" else p.b_chain
                chain.clear()
                for obj in objects:
                    chain.add().obj=obj
            elif action=="CHAINS":
                a,b=([r.obj for r in rows] for rows in (p.a_chain,p.b_chain))
                if not a or not b:
                    core.error("请先记录 A、B 两条链。","Capture chains A and B first.")
                n=core.append_pairs(scene,[(x,y,None) for x,y in zip(a,b)],grouped=True)
                spare=abs(len(a)-len(b))
                self.report({"INFO"},t(f"新增 {n} 对，未匹配 {spare} 个节点。",f"Added {n} pairs; {spare} unmatched."))
            elif action=="ADOPT":
                rows=[]
                for obj in ([p.pick_joint] if p.pick_joint else context.selected_objects):
                    c=obj.rigid_body_constraint
                    if c and not obj.get(core.TAG):
                        rows.append((c.object1,c.object2,obj))
                if not rows:
                    core.error("请在物体模式选中刚体关节。","Select existing joint objects in Object Mode.")
                core.append_pairs(scene,rows,grouped=len(rows)>1)
            elif action=="TARGET":
                group=p.pick_group
                if group and group not in p.groups:
                    core.error("请从列表选择一个裙摆连接组。","Choose a skirt connection group from the list.")
                if group and not core.source_bodies(p.pairs,group):
                    core.error("这个连接组没有启用的连接。","This group has no enabled connections.")
                if p.kind=="GROUP":
                    target_group=p.pick_target_group
                    if not group or target_group not in p.groups or group==target_group:
                        core.error("请选择两个不同的连接组。","Choose two different connection groups.")
                    left,right=core.group_sides(p.pairs,group,target_group)
                    if not left or not right:
                        core.error("两组各自需要至少一个启用且未共用的刚体。",
                                   "Each group needs at least one enabled body it does not share with the other.")
                    group_key={group,target_group}
                    for index,r in enumerate(p.targets):
                        if r.kind=="GROUP" and {r.group,r.target_group}==group_key:
                            p.target_index=index
                            break
                    else:
                        r=p.targets.add()
                        r.kind,r.group,r.target_group,r.ensure="GROUP",group,target_group,p.ensure
                        p.target_index=len(p.targets)-1
                else:
                    targets=([p.pick_target] if p.pick_target else
                             [o for o in context.selected_objects if o.rigid_body and not o.get(core.TAG)])
                    if not targets:
                        core.error("请用吸管选对象，或在视口多选已有刚体。","Pick a target or select existing rigid bodies.")
                    for obj in targets:
                        if not any(r.obj==obj and r.group==group for r in p.targets):
                            r=p.targets.add()
                            r.obj,r.kind,r.ensure=obj,p.kind,p.ensure
                            r.group=group
                    p.target_index=max(0,len(p.targets)-1)
            elif action in {"DEL_PAIR","DEL_TARGET"}:
                rows,attr=(p.pairs,"pair_index") if action=="DEL_PAIR" else (p.targets,"target_index")
                i=getattr(p,attr)
                if 0<=i<len(rows):
                    rows.remove(i)
                    setattr(p,attr,max(0,min(i,len(rows)-1)))
            elif action=="CHECK":
                _,_,pairs,*_=core.check(context)
                n=sum(r.plates for r in pairs)*2
                self.report({"INFO"},t(f"草稿：{len(pairs)} 条连接、{n} 块片、{len(p.targets)} 个对象。",
                                        f"Draft: {len(pairs)} pairs, {n} plates, {len(p.targets)} targets."))
            elif action=="APPLY":
                core.apply(context)
            elif action=="REMOVE":
                core.remove(context)
            else:
                return {"CANCELLED"}
        except (ValueError,RuntimeError) as exc:
            self.report({"ERROR"},str(exc))
            return {"CANCELLED"}
        if context.area:
            context.area.tag_redraw()
        return {"FINISHED"}


class SP_OT_cache(bpy.types.Operator):
    bl_idname="skirt_physics.cache"
    bl_label="Skirt Physics Cache"
    free: BoolProperty()

    def invoke(self,context,event):
        title=text(context,"清除烘焙" if self.free else "试烘焙",
                   "Clear bake" if self.free else "Trial bake")
        return context.window_manager.invoke_props_dialog(self,title=title)

    def draw(self,context):
        self.layout.label(text=text(context,"操作范围是整个场景的刚体世界。","This affects the whole rigid-body world."))
        world=context.scene.rigidbody_world
        if world:
            cache=world.point_cache
            self.layout.label(text=f"{cache.frame_start}–{cache.frame_end}")

    def execute(self,context):
        try:
            cache=core.validate(context).point_cache
            with context.temp_override(point_cache=cache):
                result=bpy.ops.ptcache.free_bake() if self.free else bpy.ops.ptcache.bake(bake=True)
            if "FINISHED" not in result:
                core.error("Blender 未能更新缓存。","Blender could not update the cache.")
            return {"FINISHED"}
        except (ValueError,RuntimeError) as exc:
            self.report({"ERROR"},str(exc))
            return {"CANCELLED"}


class SP_UL_pairs(bpy.types.UIList):
    def filter_items(self,context,data,propname):
        ungrouped=self.list_id=="ungrouped"
        group=self.list_id.removeprefix("group:")
        pattern=f"*{self.filter_name.casefold()}*"
        matches=[]
        for pair in getattr(data,propname):
            in_group=not pair.groups if ungrouped else group in pair.groups
            if not in_group:
                matches.append(self.bitflag_item_never_show)
                continue
            label=f"{pair.a.name if pair.a else '?'} ↔ {pair.b.name if pair.b else '?'}"
            matches.append(self.bitflag_filter_item if fnmatchcase(label.casefold(),pattern) else 0)
        return matches,[]

    def draw_item(self,context,layout,data,item,icon,active_data,active_propname,index):
        row=layout.row(align=True)
        row.prop(item,"enabled",text="")
        row.label(text=f"{item.a.name if item.a else '?'} ↔ {item.b.name if item.b else '?'}")
        if item.joint:
            row.label(text="",icon="CONSTRAINT")


class SP_UL_targets(bpy.types.UIList):
    def draw_item(self,context,layout,data,item,icon,active_data,active_propname,index):
        obj=item.obj
        row=layout.row()
        if item.kind=="GROUP":
            row.label(text=f"{item.group} ↔ {item.target_group}",icon="GROUP")
            return
        row.label(text=obj.name if obj else "?",icon="MESH_CUBE")
        if item.group:
            row.label(text=item.group)
        rb=obj.rigid_body if obj else None
        if item.kind=="GROUND":
            row.label(text=text(context,"静态代理","Static proxy"))
        elif rb:
            zh,en=("跟随动画","Animated") if rb.kinematic else (
                ("动态","Dynamic") if rb.type=="ACTIVE" else ("静态","Static"))
            row.label(text=text(context,zh,en))


class SP_PT_main(bpy.types.Panel):
    bl_idname="SP_PT_skirt_physics"
    bl_label="Skirt Physics"
    bl_category="Skirt Physics"
    bl_space_type="VIEW_3D"
    bl_region_type="UI"

    def draw(self,context):
        scene=context.scene
        p=scene.skirt_physics
        ui=self.layout
        t=lambda zh,en:text(context,zh,en)
        def button(parent,action,zh,en,icon="NONE"):
            parent.operator("skirt_physics.action",text=t(zh,en),icon=icon).action=action
        ui.prop(p,"chinese",text="简体中文")
        box=ui.box()
        box.label(text=t("1. 横向连接","1. Lateral connections"))
        pick_rig=picker.rig_from_selection(context)
        if pick_rig:
            box.prop(p,"limit_collection",text=t("限定拾取骨骼集合","Limit pick to bone collection"))
            if p.limit_collection:
                box.prop_search(p,"pick_collection",pick_rig.data,"collections_all",
                                text=t("骨骼集合","Bone collection"))
                scope=picker.collection_scope(pick_rig,p)
                box.label(text=t("实际拾取范围","Effective pick scope")+": "+(scope or t("全部有刚体的骨骼","All mapped bones")))
        if session := picker.current(context):
            box.label(text=session.status(context))
            start=max(0,len(session.picks)-4)
            if start:
                box.label(text=t(f"起点 · {session.picks[0][0].name}",f"Start · {session.picks[0][0].name}"))
            for index,(bone,body) in enumerate(session.picks[start:],start+1):
                box.label(text=f"{index}. {bone.name}",icon="CHECKMARK")
            if session.hover:
                bone, body = session.hover
                box.label(text=f"{bone.name} → {body.name}",icon="BONE_DATA")
                if len(session.hits)>1:
                    box.label(text=t(f"重叠候选 {session.index+1}/{len(session.hits)} · Tab 切换",
                                     f"Overlapping {session.index+1}/{len(session.hits)} · Tab to cycle"))
            row=box.row()
            row.enabled=len(session.picks)>=3
            row.prop(session,"closed",text=t("环链模式","Close the loop"))
            box.prop(session,"include_children",text=t("自动连选子节点","Connect child chains"))
            if branch := session.branch:
                options=box.box()
                options.label(text=t(f"选择 {branch.parent.name} 的下一节",f"Continue from {branch.parent.name}"))
                for index,(bone,body) in enumerate(branch.candidates):
                    op=options.operator("skirt_physics.action",text=f"{bone.name} · {body.name}",icon="BONE_DATA")
                    op.action,op.branch_index="CHOOSE_CHILD",index
                button(options,"CHOOSE_CHILD","在这里结束这条子链","End this child chain here")
            row=box.row()
            confirm=row.row()
            confirm.enabled=len(session.picks)>=2 and not session.branch
            button(confirm,"CONFIRM_PICK","确认添加连接","Confirm connections","CHECKMARK")
            button(row,"CANCEL_PICK","取消点选","Cancel picking","X")
        else:
            box.operator("skirt_physics.viewport_pick",text=t("在视口按顺序点骨骼","Pick bones in order"),icon="BONE_DATA")
        button(box,"POSE","使用 Blender 原生选骨","Use Blender bone selection")
        rig,bones=pose_selection(context)
        if rig:
            box.prop(rig,"show_in_front",text=t("骨骼显示在模型前面","Show bones in front"))
            box.label(text=t("左键选第一节，Shift + 左键加选第二节。","Click the first bone; Shift-click the second."))
            if p.pick_bones:
                for slot,(bone,hits) in enumerate(zip(bones[:2],core.bone_bodies(scene,rig,bones[:2]))):
                    row=box.row()
                    label=hits[0].name if len(hits)==1 else t(f"{len(hits)} 个候选刚体",f"{len(hits)} body candidates")
                    row.label(text=f"{bone.name} → {label}",icon="BONE_DATA" if len(hits)==1 else "ERROR")
                    if len(bones)<=2:
                        for body in hits:
                            op=box.operator("skirt_physics.action",text=f"{'AB'[slot]} · {body.name}",icon="MESH_CUBE")
                            op.action,op.object_name,op.slot="CANDIDATE",body.name,slot
                if len(bones)>2:
                    box.label(text=t("单对连接只使用两根骨骼。","Select two bones for a single pair."))
        button(box,"PAIR","连接两个选中节点","Connect two selected nodes")
        button(box,"ADOPT","使用指定或选中的关节","Use picked or selected joints","CONSTRAINT")
        if p.pick_joint:
            if pick_joint_only(p,p.pick_joint):
                c=p.pick_joint.rigid_body_constraint
                box.label(text=f"{c.object1.name} ↔ {c.object2.name}",icon="CONSTRAINT")
            else:
                box.label(text=t("旧的指定对象不是关节，请清空。","Clear the previous pick; it is not a joint."),icon="ERROR")
        row=box.row(align=True)
        button(row,"A","记录 A 链","Capture chain A")
        button(row,"B","记录 B 链","Capture chain B")
        row=box.row(align=True)
        row.label(text=f"A {len(p.a_chain)}  ·  B {len(p.b_chain)}")
        button(row,"CHAINS","配对 A / B 链","Pair chains A / B")
        box.prop(p,"show_pickers",text=t("高级物体选择","Object pickers"))
        if p.show_pickers:
            box.prop(p,"pick_joint",text=t("指定刚体关节","Pick rigid-body joint"))
            box.prop(p,"pick_a",text=t("刚体 A","Body A"))
            box.prop(p,"pick_b",text=t("刚体 B","Body B"))
            button(box,"PICK","添加指定刚体配对","Add picked bodies")
        box.prop(p,"focus",text=t("高亮选中节点和关节","Highlight picked nodes and joints"))
        counts=Counter(ref.name for pair in p.pairs for ref in pair.groups)
        expanded_groups=set()
        for group in p.groups:
            if count := counts[group.name]:
                section=box.box()
                section.prop(group,"expanded",text=f"{group.name} ({count})",emboss=False,
                             icon="TRIA_DOWN" if group.expanded else "TRIA_RIGHT")
                if group.expanded:
                    expanded_groups.add(group.name)
                    section.template_list("SP_UL_pairs",f"group:{group.name}",p,"pairs",p,"pair_index",
                                          rows=min(count,4))
        ungrouped=sum(not pair.groups for pair in p.pairs)
        if ungrouped:
            section=box.box()
            section.prop(p,"ungrouped_expanded",
                         text=t(f"未分组连接 ({ungrouped})",f"Ungrouped connections ({ungrouped})"),
                         emboss=False,icon="TRIA_DOWN" if p.ungrouped_expanded else "TRIA_RIGHT")
            if p.ungrouped_expanded:
                section.template_list("SP_UL_pairs","ungrouped",p,"pairs",p,"pair_index",rows=min(ungrouped,4))
        active=p.pairs[p.pair_index] if 0<=p.pair_index<len(p.pairs) else None
        show_active=active is not None and (
            any(ref.name in expanded_groups for ref in active.groups) if active.groups else p.ungrouped_expanded)
        controls=box.row()
        controls.enabled=show_active
        button(controls,"DEL_PAIR","删除选中连接","Delete selected connection","REMOVE")
        if p.applied:
            if any(pair.enabled for pair in p.pairs):
                box.label(text=t("删除后点「应用或更新」同步到场景。","Apply or update to sync deletions."),icon="INFO")
            else:
                box.label(text=t("点「移除已应用设置」清除场景中的连接。","Remove applied setup to clear the scene."),icon="INFO")
        if show_active:
            r=active
            c=r.joint.rigid_body_constraint if r.joint else None
            if r.a and r.b:
                gap=(r.a.matrix_world.translation-r.b.matrix_world.translation).length*(scene.unit_settings.scale_length or 1)
                box.label(text=t("当前原点间距","Current origin spacing")+f"  {gap*100:.1f} cm")
                if not c:
                    box.label(text=t("预计沿横向轴","Estimated along link")+
                              f"  {max(0,gap-r.compress)*100:.1f}–{(gap+r.extend)*100:.1f} cm")
            if c:
                box.prop(r,"axis",text=t("已有局部轴","Existing local axis"))
                lo=getattr(c,f"limit_lin_{r.axis}_lower")*(scene.unit_settings.scale_length or 1)
                hi=getattr(c,f"limit_lin_{r.axis}_upper")*(scene.unit_settings.scale_length or 1)
                box.label(text=f"{r.axis.upper()}: {lo*100:.1f} … {hi*100:.1f} cm" if
                          getattr(c,f"use_limit_lin_{r.axis}") else t("此轴行程未启用","Axis limit disabled"))
                box.prop(r,"edit_limit",text=t("修改此轴行程","Edit this axis"))
            if not c or r.edit_limit:
                box.prop(r,"extend",text=t("允许拉开 (m)","Extension (m)"))
                box.prop(r,"compress",text=t("允许压近 (m)","Compression (m)"))
            box=ui.box()
            box.label(text=t("2. 搭接碰撞片","2. Overlapping plates"))
            box.prop(r,"plates",text=t("为这对生成碰撞片","Add plates for this pair"))
            if r.plates:
                box.prop(r,"coverage",text=t("单片长度 / 节点间距","Plate length / spacing"))
                box.prop(r,"height",text=t("片高 (m)","Height (m)"))
                box.prop(r,"thickness",text=t("厚度 (m)","Thickness (m)"))
                box.prop(r,"offset",text=t("错层 (m)","Offset (m)"))
            box.prop(p,"advanced",text=t("高级","Advanced"))
            if p.advanced:
                if r.plates:
                    box.prop(r,"margin",text=t("片碰撞余量 (m)","Plate margin (m)"))
                if not c:
                    box.prop(r,"spring",text=t("回弹强度","Spring stiffness"))
                    box.prop(r,"damping",text=t("阻尼","Damping"))
                    box.prop(r,"slip",text=t("侧向错位 (m)","Cross-axis travel (m)"))
                    box.prop(r,"limit_twist",text=t("限制横向轴扭转","Limit twist around link"))
                    if r.limit_twist:
                        box.prop(r,"twist",text=t("允许扭转","Allowed twist"))
        box=ui.box()
        box.label(text=t("3. 与谁碰撞","3. Collision targets"))
        if p.groups:
            box.prop_search(p,"pick_group",p,"groups",text=t("裙摆连接组","Skirt connection group"))
            if not p.pick_group and p.kind!="GROUP":
                box.label(text=t("未选组时使用全部启用的连接","With no group selected, use all enabled connections"))
        box.prop(p,"kind",text=t("类型","Kind"))
        if p.kind=="GROUP":
            box.prop_search(p,"pick_target_group",p,"groups",text=t("目标连接组","Target connection group"))
        else:
            box.prop(p,"pick_target",text=t("对象","Object"))
        if p.kind in {"BODY","GROUP"}:
            box.prop(p,"ensure",text=t("按需尝试补通道","Add a collision layer if needed"))
        if p.kind=="GROUP":
            button(box,"TARGET","添加组间碰撞","Add group collision","ADD")
        else:
            button(box,"TARGET","添加对象或所选刚体","Add picked or selected bodies","ADD")
        box.template_list("SP_UL_targets","",p,"targets",p,"target_index",rows=2)
        if p.targets and p.target_index<len(p.targets):
            target=p.targets[p.target_index]
            if target.kind in {"BODY","GROUP"}:
                target_box=box.column()
                target_box.prop(target,"ensure",text=t("按需尝试补通道","Add a collision layer if needed"))
                if target.kind=="GROUP":
                    n,total=core.group_contacts(scene,target.group,target.target_group)
                else:
                    n,total=core.contacts(scene,target.obj,target.group)
                target_box.label(text=t("当前允许碰撞","Currently allowed")+f"  {n}/{total}")
            button(box,"DEL_TARGET","从草稿移除此碰撞目标","Remove draft target","REMOVE")
        if p.advanced:
            box.prop(p,"tune_response",text=t("调整裙摆刚体接触参数","Override skirt body contact response"))
            if p.tune_response:
                box.prop(p,"friction",text=t("摩擦","Friction"))
                box.prop(p,"bounce",text=t("弹性","Bounciness"))
        ui.prop(p,"preview",text=t("视口预览","Viewport preview"))
        if p.preview:
            ui.label(text=t("青／橙：搭接片   紫：预计缺口","Cyan/orange: plates; magenta: estimated gap"))
        button(ui,"CHECK","检查草稿","Inspect draft")
        button(ui,"APPLY","应用或更新（缓存起始帧）","Apply or update (cache start)","CHECKMARK")
        if p.applied:
            button(ui,"REMOVE","移除已应用设置","Remove applied setup","TRASH")
        world=scene.rigidbody_world
        if world:
            baked=world.point_cache.is_baked
            ui.operator("skirt_physics.cache",text=t("清除整个刚体世界烘焙","Clear world bake") if baked else
                        t("试烘焙刚体世界","Trial bake rigid-body world")).free=baked


def focus_lines(context, p):
    """Collect viewport-space focus markers independently of the plate preview."""
    groups = [[], [], []]
    size = core.length(context.scene, .011)

    def cross(point, index):
        for axis in range(3):
            delta = Vector(tuple(size if axis == i else 0 for i in range(3)))
            groups[index].extend((point - delta, point + delta))

    def mark_bone(rig, bone, index):
        head, tail = (rig.matrix_world @ v for v in (bone.head, bone.tail))
        groups[index].extend((head, tail))
        cross(head, index)
        cross(tail, index)

    def mark_body(body, index):
        bone_ref = core.body_bone(body)
        if bone_ref:
            mark_bone(*bone_ref, index)
        elif body.type == "MESH":
            points = [body.matrix_world @ Vector(v) for v in body.bound_box]
            # Blender's bound_box order differs from the plate mesh order.
            for i, j in ((0,1),(1,2),(2,3),(3,0),(4,5),(5,6),(6,7),(7,4),(0,4),(1,5),(2,6),(3,7)):
                groups[index].extend((points[i], points[j]))
        cross(body.matrix_world.translation, index)

    def mark_pair(a, b, joint=None):
        mark_body(a, 0)
        mark_body(b, 1)
        groups[2].extend((a.matrix_world.translation, b.matrix_world.translation))
        if joint:
            cross(joint.matrix_world.translation, 2)

    if session := picker.current(context):
        if branch := session.branch:
            parent_end=session.rig.matrix_world @ branch.parent.tail
            mark_bone(session.rig,branch.parent,2)
            for bone in {bone for bone,_ in branch.candidates}:
                mark_bone(session.rig,bone,0)
                groups[0].extend((parent_end,session.rig.matrix_world @ bone.head))
            if session.hover:
                bone,body=session.hover
                mark_bone(session.rig,bone,1)
                cross(body.matrix_world.translation,1)
            return groups
        for index,(bone,body) in enumerate(session.picks):
            color=0 if index==0 else 1
            mark_bone(session.rig,bone,color)
            cross(body.matrix_world.translation,color)
        if session.hover:
            bone, body = session.hover
            mark_bone(session.rig,bone,2)
            cross(body.matrix_world.translation,2)
        for a,b in picker.ordered_edges(len(session.picks),session.closed):
            groups[2].extend(session.picks[i][1].matrix_world.translation for i in (a,b))
        return groups
    if not p.focus:
        return groups
    if p.focus_draft and p.pairs and p.pair_index < len(p.pairs):
        row = p.pairs[p.pair_index]
        if row.a and row.b:
            mark_pair(row.a, row.b, row.joint)
            return groups
    rig, bones = pose_selection(context)
    if p.pick_bones and rig and bones and not (p.show_pickers and (p.pick_a or p.pick_b)):
        for i, bone in enumerate(bones[:2]):
            mark_bone(rig, bone, i)
        mapping = core.bone_bodies(context.scene, rig, bones[:2])
        if len(mapping) == 2 and all(len(items) == 1 for items in mapping):
            a, b = (items[0] for items in mapping)
            groups[2].extend((a.matrix_world.translation, b.matrix_world.translation))
        return groups
    selected = [o for o in context.selected_objects if pick_joint_only(p, o)]
    if pick := p.pick_joint:
        if pick_joint_only(p, pick):
            selected = [pick]
    if p.show_pickers and (p.pick_a or p.pick_b) and not p.focus_draft:
        for i, body in enumerate((p.pick_a, p.pick_b)):
            if body and pick_body_only(p, body):
                mark_body(body, i)
    elif selected:
        for obj in selected[:8]:
            c = obj.rigid_body_constraint
            mark_pair(c.object1, c.object2, obj)
    return groups


def draw_preview():
    context=bpy.context
    scene=getattr(context,"scene",None)
    p=getattr(scene,"skirt_physics",None)
    if not p or not (p.preview or p.focus or picker.current(context)):
        return
    import gpu
    from gpu_extras.batch import batch_for_shader
    groups=[[],[],[],[]]
    for pair in (p.pairs if p.preview else ()):
        if not pair.enabled or not pair.a or not pair.b:
            continue
        try:
            a,b,x,y,z=core.frame_for(pair)
            groups[0].extend((a,b))
            if not pair.plates:
                continue
            for i,(_,matrix,half) in enumerate(core.plates(scene,pair)):
                points=[matrix@Vector(tuple(x*y for x,y in zip(v,half))) for v in core.VERTS]
                groups[i+1].extend(points[j] for edge in core.EDGES for j in edge)
            if pair.joint:
                c=pair.joint.rigid_body_constraint
                if not c:
                    continue
                rotation=pair.joint.matrix_world.to_quaternion()
                axis=rotation@Vector(tuple(float(a==pair.axis) for a in "xyz"))
                if abs(axis.dot(x))<.95:
                    continue
                if pair.edit_limit:
                    travel=core.length(scene,pair.extend if axis.dot(x)>0 else pair.compress)
                else:
                    if not getattr(c,f"use_limit_lin_{pair.axis}"):
                        continue
                    suffix="upper" if axis.dot(x)>0 else "lower"
                    travel=abs(getattr(c,f"limit_lin_{pair.axis}_{suffix}"))
            else:
                travel=core.length(scene,pair.extend)
            gap=max(0,(b-a).length*(.18-pair.coverage)+travel)
            if gap:
                center=(a+b)*.5+z*core.length(scene,.022)
                groups[3].extend((center-x*gap*.5,center+x*gap*.5))
        except (ValueError,RuntimeError):
            continue
    shader=gpu.shader.from_builtin("UNIFORM_COLOR")
    for positions,color in zip(groups,((.4,.9,.4,1),(.1,.85,1,1),(1,.55,.2,1),(1,.15,.8,1))):
        if positions:
            shader.bind()
            shader.uniform_float("color",color)
            batch_for_shader(shader,"LINES",{"pos":positions}).draw(shader)

    focus=focus_lines(context,p)
    region=context.region
    if not region or not any(focus):
        return
    shader=gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
    depth=gpu.state.depth_test_get()
    gpu.state.depth_test_set("NONE")
    try:
        for lines,color in zip(focus,((.12,.95,1,1),(1,.56,.12,1),(.98,.94,.45,1))):
            if not lines:
                continue
            shader.bind()
            shader.uniform_float("viewportSize",(region.width,region.height))
            shader.uniform_float("lineWidth",3.5)
            shader.uniform_float("color",color)
            batch_for_shader(shader,"LINES",{"pos":lines}).draw(shader)
    finally:
        gpu.state.depth_test_set(depth)


classes=(SP_Group,SP_Pair,SP_Object,SP_Target,SP_Backup,SP_State,SP_OT_action,SP_OT_cache,
         SP_UL_pairs,SP_UL_targets,picker.SP_OT_viewport_pick,SP_PT_main)


def register():
    global handle
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.skirt_physics=PointerProperty(type=SP_State)
    if not bpy.app.background:
        handle=bpy.types.SpaceView3D.draw_handler_add(draw_preview,(),"WINDOW","POST_VIEW")


def unregister():
    global handle
    if handle:
        bpy.types.SpaceView3D.draw_handler_remove(handle,"WINDOW")
        handle=None
    picker.clear()
    del bpy.types.Scene.skirt_physics
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
