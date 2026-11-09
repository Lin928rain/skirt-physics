# Skirt Physics for Blender

[简体中文](README.zh-CN.md)

Skirt Physics adds lateral rigid-body joints and overlapping collision plates to existing skirt rigs. It uses Blender's native rigid-body world and is designed for local adjustments to an existing setup, such as an imported PMX skirt.

**0.1.3 is a preview release.** Tested on Blender 5.2.2 LTS for Windows. Blender 5.2 or later is required. The panel defaults to English and supports Simplified Chinese.

## Install

1. Download the extension ZIP from [Releases](https://github.com/Lin928rain/skirt-physics/releases). Keep it zipped.
2. In Blender, open **Edit → Preferences → Get Extensions**. Choose **Install from Disk** in the top-right menu, select the ZIP, and enable **Skirt Physics**.
3. In the 3D Viewport, press **N** and open the **Skirt Physics** tab. Enable **简体中文** to switch the main controls to Simplified Chinese.

## Quick start

1. Open a copy of a model with a configured rigid-body world. For a PMX model, build the physics in mmd_tools first. Move the timeline to the rigid-body cache start frame.
2. Select the lateral joints to modify and click **Use picked or selected joints**. You can also pick a hidden joint by name. To create joints, click **Pick two bones in viewport**. Hover to highlight a bone with a mapped rigid body. Click each endpoint and press Enter to add the pair. Use Tab to cycle overlapping candidates or multiple bodies for one bone, and Esc to cancel. Restrict picking to a bone collection to avoid nearby wings or accessories. Recognized skirt collections such as Q on Odette are selected by default. To pair chains, capture two contiguous chains and review the proposed pairs.
3. Review the viewport preview. Green lines show connections, cyan and orange show the two plates, and magenta marks estimated gaps where the joint axis supports that calculation. Existing travel limits stay as authored until you opt in to edit a specific local axis.
4. Under **Collision targets**, reuse existing rigid bodies for legs, ribbons, or other objects, or add a static box proxy for a flat floor. The panel shows which pairs can currently collide. Automatic layer allocation is optional and refuses changes that would also enable unrelated collisions.
5. Click **Inspect draft → Apply or update → Trial bake rigid-body world**. Reapplying replaces the previous generated setup. To revert, clear the bake if needed, return to the cache start frame, and click **Remove applied setup**.

## Scope and known issues

- Plates are compound shapes attached to their parent bodies and share their collision rules. This version requires box-shaped parent bodies with unit world scale and no existing rigid-body children.
- The tools operate within a single Blender rigid-body world. Clearing and baking the cache affects that entire world. The compound setup is intended for the .blend workflow and does not export as an equivalent PMX collision shape.
- The ZIP was installed in an isolated Blender profile. Background tests covered generation, rebuild, removal, baking, and reopening two PMX model copies. Interactive viewport testing is pending.
- Blender reported compound-body dependency-cycle warnings in testing. Both larger PMX test runs also hit a Blender shutdown error after saving. The saved files reopened successfully. Use a copy of your production file while evaluating this release.

## Build from source

From the repository root, run:

~~~sh
blender --command extension build --source-dir skirt_physics --output-dir .
~~~

Licensed under [GPL-3.0-or-later](LICENSE).
