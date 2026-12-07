# SPDX-License-Identifier: GPL-3.0-or-later
"""Native rigid-body operations. The panel keeps drafts separate from applied objects."""
import itertools
import json
import uuid
import bpy
from mathutils import Matrix, Vector

TAG = "skirt_physics_build"
VERTS = list(itertools.product((-1, 1), repeat=3))
FACES = ((0,1,3,2),(4,6,7,5),(0,4,5,1),(2,3,7,6),(0,2,6,4),(1,5,7,3))
EDGES = [(i,j) for i in range(8) for j in range(i+1,8)
         if sum(x!=y for x,y in zip(VERTS[i],VERTS[j]))==1]


def error(zh,en):
    p = bpy.context.scene.skirt_physics
    raise ValueError(zh if p.chinese else en)


def members(scene,joints=False):
    w=scene.rigidbody_world
    c=(w.constraints if joints else w.collection) if w else None
    key="rigid_body_constraint" if joints else "rigid_body"
    return {o for o in c.all_objects if getattr(o,key)} if c else set()


def owned(token):
    return {o for o in bpy.data.objects if token and o.get(TAG)==token}


def key(a,b):
    return frozenset((a,b))


def get_state(obj):
    rb,c=obj.rigid_body,obj.rigid_body_constraint
    if rb:
        return {"shape":rb.collision_shape,"bits":list(rb.collision_collections),"friction":rb.friction,"bounce":rb.restitution}
    if c:
        return {k:getattr(c,k) for axis in "xyz" for k in
                (f"use_limit_lin_{axis}",f"limit_lin_{axis}_lower",f"limit_lin_{axis}_upper")}
    return {}


def restore(obj,state):
    if obj.rigid_body:
        rb=obj.rigid_body
        for key,attr in (("shape","collision_shape"),("bits","collision_collections"),
                         ("friction","friction"),("bounce","restitution")):
            if key in state:
                setattr(rb,attr,state[key])
    elif obj.rigid_body_constraint:
        for k,v in state.items():
            setattr(obj.rigid_body_constraint,k,v)


def delete(objects):
    for obj in sorted(objects,key=lambda o: not bool(o.rigid_body_constraint)):
        mesh=obj.data if obj.type=="MESH" else None
        bpy.data.objects.remove(obj,do_unlink=True)
        if mesh and mesh.users==0:
            bpy.data.meshes.remove(mesh)


def prior(p):
    return {s.obj:json.loads(s.payload) for s in p.backups if s.obj}


def validate(context,editing=False):
    scene=context.scene
    world=scene.rigidbody_world
    if not world or not world.collection:
        error("请先构建刚体物理。","Prepare the rigid-body world first.")
    if editing and world.point_cache.is_baked:
        error("请先确认并清除整个刚体世界的烘焙。","Clear the world bake before editing.")
    if editing and scene.frame_current!=world.point_cache.frame_start:
        error("请先回到刚体缓存起始帧。","Go to the rigid-body cache start frame.")
    return world


def selected_bodies(context,chain=False):
    if context.mode!="POSE":
        bodies=[o for o in context.selected_objects if o.rigid_body and not o.get(TAG)]
        if chain or len(bodies)!=2:
            error("请选择两个刚体，或在姿态模式选择骨骼。","Select two bodies, or select bones in Pose Mode.")
        return bodies
    rig=context.object
    bones=list(context.selected_pose_bones or [])
    if chain:
        roots=[b for b in bones if b.parent not in bones]
        if len(roots)!=1:
            error("请选择一条连续骨链。","Select one contiguous chain.")
        order=[roots[0]]
        while len(order)<len(bones):
            children=[b for b in bones if b.parent==order[-1]]
            if len(children)!=1:
                error("骨链有分叉或不连续。","The chain is branched or disconnected.")
            order.append(children[0])
        bones=order
    elif len(bones)!=2:
        error("请选择两根姿态骨骼。","Select two pose bones.")
    result=[]
    mapping=bone_bodies(context.scene,rig,bones)
    for bone,hits in zip(bones,mapping):
        if len(hits)!=1:
            error(f"{bone.name} 对应 {len(hits)} 个刚体，请用高级物体选择明确指定。",
                  f"{bone.name} maps to {len(hits)} bodies. Choose an explicit body under Object pickers.")
        result.append(hits[0])
    return result


def bone_bodies(scene,rig,bones):
    """Resolve exact names under the selected rig, including PMX/MMR metadata."""
    names={b.name for b in bones}
    by_name={name:set() for name in names}
    descendants=set(rig.children_recursive)
    root=rig.parent
    while root:
        is_mmd_root=getattr(root,"mmd_type",None)=="ROOT"
        is_mmr_root=getattr(getattr(root,"mmr_bone",None),"mmr_type",None)=="ROOT"
        if is_mmd_root or is_mmr_root:
            # PMX/MMR can put rigid bodies beside the armature under the model root.
            descendants.update(root.children_recursive)
            break
        root=root.parent
    for obj in members(scene):
        if obj not in descendants or obj.get(TAG):
            continue
        if obj.parent==rig and obj.parent_type=="BONE" and obj.parent_bone in names:
            by_name[obj.parent_bone].add(obj)
        for attr in ("mmd_rigid","mmr_bone"):
            name=getattr(getattr(obj,attr,None),"bone",None)
            if name in names:
                by_name[name].add(obj)
    return [sorted(by_name[b.name],key=lambda o:o.name) for b in bones]


def body_bone(body):
    """Find the pose bone for a highlighted body without changing selection."""
    if body.parent and body.parent.type=="ARMATURE" and body.parent_type=="BONE":
        rig=body.parent
        bone=rig.pose.bones.get(body.parent_bone)
        return (rig,bone) if bone else None
    names={getattr(getattr(body,key,None),"bone","") for key in ("mmd_rigid","mmr_bone")}-{""}
    parent=body.parent
    while parent:
        rigs=[o for o in parent.children if o.type=="ARMATURE"]
        if parent.type=="ARMATURE":
            rigs.append(parent)
        hits=[(rig,rig.pose.bones[n]) for rig in rigs for n in names if n in rig.pose.bones]
        if hits:
            return hits[0] if len(hits)==1 else None
        parent=parent.parent
    return None


def append_pairs(scene,triples,grouped=False):
    p=scene.skirt_physics
    known={key(r.a,r.b) for r in p.pairs}
    lookup={}
    for j in members(scene,True)-owned(p.applied):
        c=j.rigid_body_constraint
        lookup.setdefault(key(c.object1,c.object2),[]).append(j)
    planned=[]
    members_of_group=set()
    for a,b,j in triples:
        if not a or not b or a==b or not a.rigid_body or not b.rigid_body:
            error("每条连接需要两个不同的刚体。","Each connection needs two distinct rigid bodies.")
        k=key(a,b)
        if grouped:
            members_of_group.add(k)
        if k in known:
            continue
        choices=lookup.get(k,[])
        if not j and len(choices)>1:
            error("这两个刚体之间有多个关节，请明确选择关节。","Select the exact joint for this pair.")
        planned.append((a,b,j or (choices[0] if choices else None)))
        known.add(k)
    for a,b,j in planned:
        row=p.pairs.add()
        row.a,row.b,row.joint=a,b,j
    if members_of_group:
        group=p.groups.add()
        group.name=f"连接组 {len(p.groups)}" if p.chinese else f"Connection group {len(p.groups)}"
        group.expanded=True
        for row in p.pairs:
            if key(row.a,row.b) in members_of_group:
                row.groups.add().name=group.name
        p.pick_group=group.name
    if planned:
        p.pair_index=len(p.pairs)-1
        p.preview=True
    return len(planned)


def length(scene,meters):
    return meters/(scene.unit_settings.scale_length or 1)


def frame_for(pair):
    a,b=pair.a.matrix_world.translation,pair.b.matrix_world.translation
    tangent=b-a
    if tangent.length<1e-6:
        error("刚体原点重合。","Body origins coincide.")
    x=tangent.normalized()
    z=pair.a.matrix_world.to_quaternion()@Vector((0,0,1))
    y=z.cross(x)
    if y.length<1e-5:
        y=Vector((0,1,0)).cross(x)
    if y.length<1e-5:
        y=Vector((1,0,0)).cross(x)
    y.normalize()
    return a,b,x,y,x.cross(y).normalized()


def plates(scene,p):
    a,b,x,y,z=frame_for(p)
    d=(b-a).length
    half=(d*p.coverage*.5,length(scene,p.thickness)*.5,length(scene,p.height)*.5)
    for parent,t,sign in ((p.a,.41,-1),(p.b,.59,1)):
        matrix=Matrix((x,y,z)).transposed().to_4x4()
        matrix.translation=a.lerp(b,t)+y*sign*length(scene,p.offset)*.5
        yield parent,matrix,half


def box(label,half,collection,token):
    mesh=bpy.data.meshes.new(label)
    mesh.from_pydata([tuple(a*b for a,b in zip(v,half)) for v in VERTS],[],FACES)
    mesh.update()
    return link(label,mesh,collection,token)


def link(label,mesh,collection,token):
    o=bpy.data.objects.new(label,mesh)
    o[TAG]=token
    o.hide_render=True
    o.display_type="WIRE"
    collection.objects.link(o)
    return o


def op_on(context,obj,op,**kwargs):
    with context.temp_override(object=obj,active_object=obj):
        if "FINISHED" not in op(**kwargs):
            error("Blender 无法创建物理对象。","Blender could not create the physics object.")


def child(context,obj,parent,local,margin,custom=True):
    obj.parent=parent
    obj.matrix_basis=local
    op_on(context,obj,bpy.ops.rigidbody.object_add)
    rb=obj.rigid_body
    rb.collision_shape="BOX"
    rb.use_margin=custom
    rb.collision_margin=margin


def limit(scene,c,axis,p):
    setattr(c,f"use_limit_lin_{axis}",True)
    setattr(c,f"limit_lin_{axis}_lower",-length(scene,p.compress))
    setattr(c,f"limit_lin_{axis}_upper",length(scene,p.extend))


def joint(context,p,token):
    a,b,x,y,z=frame_for(p)
    obj=link("SP Joint "+p.a.name+" / "+p.b.name,None,context.scene.collection,token)
    mat=Matrix((x,y,z)).transposed().to_4x4()
    mat.translation=(a+b)*.5
    obj.matrix_world=mat
    obj.empty_display_size=.03
    op_on(context,obj,bpy.ops.rigidbody.constraint_add,type="GENERIC_SPRING")
    c=obj.rigid_body_constraint
    c.object1,c.object2=p.a,p.b
    c.disable_collisions=True
    limit(context.scene,c,"x",p)
    for axis in "yz":
        setattr(c,f"use_limit_lin_{axis}",True)
        setattr(c,f"limit_lin_{axis}_lower",-length(context.scene,p.slip))
        setattr(c,f"limit_lin_{axis}_upper",length(context.scene,p.slip))
    if p.limit_twist:
        c.use_limit_ang_x=True
        c.limit_ang_x_lower=-p.twist
        c.limit_ang_x_upper=p.twist
    c.use_spring_x=True
    c.spring_stiffness_x=p.spring
    c.spring_damping_x=p.damping
    return obj


def ground(context,source,token):
    corners=[source.matrix_world@Vector(v) for v in source.bound_box]
    lo=Vector([min(v[i] for v in corners) for i in range(3)])
    hi=Vector([max(v[i] for v in corners) for i in range(3)])
    d=length(context.scene,.01)
    lo.z=min(lo.z,hi.z-d)
    o=box("SP Ground "+source.name,tuple(max((b-a)*.5,d*.5) for a,b in zip(lo,hi)),
          context.scene.collection,token)
    o.location=(lo+hi)*.5
    op_on(context,o,bpy.ops.rigidbody.object_add,type="PASSIVE")
    o.rigid_body.collision_collections=[False]*20
    return o


def blocked_pairs(joints):
    return {key(c.object1,c.object2) for o in joints
            if (c:=o.rigid_body_constraint).enabled and c.disable_collisions}


def overlap(a,b):
    return any(x and y for x,y in zip(a,b))


def collision_plan(bodies,target_sources,blocked):
    masks={o:list(o.rigid_body.collision_collections) for o in bodies}
    allowed=blocked|{key(a,b) for b,sources in target_sources.items() for a in sources if a!=b}
    free_channels=[i for i in range(20) if not any(bits[i] for bits in masks.values())]
    assigned={}

    def conflict(group):
        return next(((a,b) for a,b in itertools.combinations(group,2)
                     if key(a,b) not in allowed and not overlap(masks[a],masks[b])),None)

    for target,sources in target_sources.items():
        links=[a for a in sources if a!=target]
        if any(key(a,target) in blocked for a in links):
            error(f"{target.name} 的请求与关节禁碰冲突。",
                  f"A joint disables requested contact with {target.name}.")
        missing=[a for a in links if not overlap(masks[a],masks[target])]
        if not missing:
            continue
        group={target,*missing}
        if pair:=conflict(group):
            a,b=pair
            error(f"添加 {target.name} 会连带改变 {a.name} 与 {b.name} 的碰撞。请手动分组。",
                  f"Adding {target.name} would also enable {a.name} / {b.name}. Set layers manually.")
        channel=next((i for i,current in assigned.items() if not conflict(current|group)),None)
        if channel is None:
            if not free_channels:
                error("刚体世界没有空闲的碰撞通道。","No free collision layer.")
            channel=free_channels.pop(0)
        assigned.setdefault(channel,set()).update(group)
        for o in group:
            masks[o][channel]=True
    return {o:mask for o,mask in masks.items() if mask!=list(o.rigid_body.collision_collections)}


def source_bodies(pairs,group=""):
    return {body for pair in pairs if pair.enabled and (not group or group in pair.groups)
            for body in (pair.a,pair.b) if body and body.rigid_body}


def group_sides(pairs,source_group,target_group):
    sources=source_bodies(pairs,source_group)
    targets=source_bodies(pairs,target_group)
    return sources-targets,targets-sources


def check(context,editing=False):
    scene=context.scene
    p=scene.skirt_physics
    world=validate(context,editing)
    pairs=[r for r in p.pairs if r.enabled]
    if not pairs:
        error("请添加并启用至少一条连接。","Add an enabled connection.")
    generated=owned(p.applied)
    original=prior(p)
    bodies=members(scene)-generated
    joints=members(scene,True)-generated
    lookup={}
    for o in joints:
        c=o.rigid_body_constraint
        lookup.setdefault(key(c.object1,c.object2),set()).add(o)
    seen=set()
    for r in pairs:
        k=key(r.a,r.b)
        if not r.a or not r.b or r.a==r.b or not k<=bodies or k in seen:
            error("存在重复、无效或跨刚体世界的配对。","Invalid, duplicate or out-of-world pair.")
        seen.add(k)
        frame_for(r)
        if r.joint:
            if r.joint not in lookup.get(k,set()) or not r.joint.rigid_body_constraint.enabled:
                error("所选关节已禁用或已改接其他刚体。","The selected joint is disabled or reconnected.")
            if r.edit_limit and r.joint.rigid_body_constraint.type not in {"GENERIC","GENERIC_SPRING"}:
                error("已有行程只支持通用和通用弹簧关节。","Editing limits requires a generic or generic spring joint.")
        elif k in lookup:
            error("这对刚体已有关节，请改为使用已有的连接。","This pair already has a joint. Adopt it instead.")
        if r.plates:
            for o in (r.a,r.b):
                shape=original.get(o,{}).get("shape",o.rigid_body.collision_shape)
                scale=o.matrix_world.to_scale()
                if o.type!="MESH" or shape!="BOX" or any(abs(s-1)>1e-4 for s in scale):
                    error(f"{o.name}：搭接片要求世界缩放为 1 的盒形刚体。",
                          f"{o.name}: plates require a unit-scale box body.")
                if any(c.rigid_body and c not in generated for c in o.children):
                    error(f"{o.name} 已有刚体子物体。",f"{o.name} already has a rigid child.")
    seen_targets=set()
    sources=source_bodies(pairs)
    for r in p.targets:
        if r.kind=="GROUP":
            if not r.group or not r.target_group or r.group==r.target_group or (
                    r.group not in p.groups or r.target_group not in p.groups):
                error("请选择两个不同的连接组。","Choose two different connection groups.")
            target_key=frozenset((r.group,r.target_group))
            if target_key in seen_targets:
                error("这两个连接组之间已有碰撞设置。","These groups already have a collision setting.")
            seen_targets.add(target_key)
            continue
        scoped_sources=source_bodies(pairs,r.group) if r.group else sources
        if not scoped_sources:
            continue
        o=r.obj
        target_key=(o,r.group)
        if not o or o not in set(scene.objects)|bodies or o in generated or target_key in seen_targets:
            error("碰撞对象缺失、重复或不在场景中。","Missing, duplicate or out-of-scene collision target.")
        seen_targets.add(target_key)
        if r.kind=="BODY" and (o not in bodies or o in scoped_sources):
            error("请选择同一刚体世界中、裙摆配对之外的已有刚体。",
                  "Select an existing world body outside the selected skirt pairs.")
        if r.kind=="GROUND" and (o.type!="MESH" or o.rigid_body):
            error("静态代理需要没有刚体的网格；已有刚体请选择复用。",
                  "Ground proxy needs a mesh without a rigid body. Reuse an existing body instead.")
    return p,world,pairs,sources,bodies,joints,generated,original


def apply(context):
    p,world,pairs,sources,bodies,joints,old,original=check(context,True)
    scene=context.scene
    token=uuid.uuid4().hex
    before={o:get_state(o) for o in original}
    saved={}
    enabled=world.enabled
    world.enabled=False
    def remember(o,*fields):
        now=get_state(o)
        before.setdefault(o,now)
        data=saved.setdefault(o,{})
        for field in fields or now:
            data[field]=original.get(o,{}).get(field,now[field])
    try:
        for o,data in original.items():
            restore(o,data)
        for r in pairs:
            if not r.joint:
                joints.add(joint(context,r,token))
            elif r.edit_limit:
                remember(r.joint, f"use_limit_lin_{r.axis}", f"limit_lin_{r.axis}_lower", f"limit_lin_{r.axis}_upper")
                limit(scene,r.joint.rigid_body_constraint,r.axis,r)
        target_sources={}
        ground_proxies={}
        blocked=blocked_pairs(joints)
        for r in p.targets:
            if r.kind=="GROUP":
                if r.ensure:
                    left,right=group_sides(pairs,r.group,r.target_group)
                    for obj in right:
                        eligible={body for body in left if key(body,obj) not in blocked}
                        target_sources.setdefault(obj,set()).update(eligible)
                continue
            scoped_sources=source_bodies(pairs,r.group) if r.group else sources
            if not scoped_sources:
                continue
            if r.kind=="GROUND":
                if r.obj not in ground_proxies:
                    ground_proxies[r.obj]=ground(context,r.obj,token)
                    bodies.add(ground_proxies[r.obj])
                obj=ground_proxies[r.obj]
            elif r.ensure:
                obj=r.obj
            else:
                continue
            target_sources.setdefault(obj,set()).update(scoped_sources)
        for obj,mask in collision_plan(bodies,target_sources,blocked).items():
            if obj.get(TAG)!=token:
                remember(obj,"bits")
            obj.rigid_body.collision_collections=mask
        if p.tune_response:
            for o in sources:
                remember(o,"friction","bounce")
                o.rigid_body.friction=p.friction
                o.rigid_body.restitution=p.bounce
        for o in {o for r in pairs if r.plates for o in (r.a,r.b)}:
            remember(o,"shape")
            rb=o.rigid_body
            margin,custom=rb.collision_margin,rb.use_margin
            rb.collision_shape="COMPOUND"
            helper=link("SP Original "+o.name,o.data.copy(),world.collection,token)
            child(context,helper,o,Matrix.Identity(4),margin,custom)
        for r in pairs:
            if r.plates:
                for o,matrix,half in plates(scene,r):
                    helper=box("SP Plate "+o.name,half,world.collection,token)
                    child(context,helper,o,o.matrix_world.inverted()@matrix,length(scene,r.margin))
    except Exception:
        delete(owned(token))
        for o,data in before.items():
            restore(o,data)
        raise
    else:
        delete(old)
        p.backups.clear()
        for obj,data in saved.items():
            item=p.backups.add()
            item.obj,item.payload=obj,json.dumps(data)
        p.applied=token
    finally:
        world.enabled=enabled
        context.view_layer.update()


def remove(context):
    world=validate(context,True)
    p=context.scene.skirt_physics
    enabled=world.enabled
    world.enabled=False
    try:
        delete(owned(p.applied))
        for o,data in prior(p).items():
            restore(o,data)
        p.backups.clear()
        p.applied=""
    finally:
        world.enabled=enabled
        context.view_layer.update()


def contacts(scene,target,group=""):
    sources=source_bodies(scene.skirt_physics.pairs,group)
    bodies=members(scene)
    if target not in bodies:
        return 0,len(sources)
    blocked=blocked_pairs(members(scene,True))
    return sum(o in bodies and o!=target and key(o,target) not in blocked and
               overlap(o.rigid_body.collision_collections,target.rigid_body.collision_collections)
               for o in sources),len(sources)


def group_contacts(scene,source_group,target_group):
    left,right=group_sides(scene.skirt_physics.pairs,source_group,target_group)
    bodies=members(scene)
    left,right=left&bodies,right&bodies
    blocked=blocked_pairs(members(scene,True))
    count=sum(key(a,b) not in blocked and
              overlap(a.rigid_body.collision_collections,b.rigid_body.collision_collections)
              for a in left for b in right)
    return count,len(left)*len(right)
