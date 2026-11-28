from .i18n import iface as _ir_iface
import hashlib
import json
import math
import os
from pathlib import Path
import queue
import textwrap
import threading
import uuid

import bpy
import blf
import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix, Vector
from bpy.props import BoolProperty, CollectionProperty, FloatProperty, FloatVectorProperty, EnumProperty, IntProperty, PointerProperty, StringProperty
from bpy_extras.io_utils import ImportHelper, ExportHelper

_handler=None
_jobs=[]
_solve_resumes={}


def color_good_get(self):
    return float(self.get('color_good',self.get('display_tolerance',3.0)))


def color_poor_get(self):
    return max(float(self.get('color_poor',2*self.get('display_tolerance',3.0))),color_good_get(self)+.01)


def color_good_set(self,value):
    poor=color_poor_get(self)
    self['color_good']=value
    self['color_poor']=max(poor,value+.01)


def color_poor_set(self,value):
    self['color_poor']=max(value,color_good_get(self)+.01)


class IRObservation(bpy.types.PropertyGroup):
    image_id: StringProperty()
    point_id: StringProperty()
    x: FloatProperty(name='Pixel X',precision=3,min=0)
    y: FloatProperty(name='Pixel Y (From Top)',precision=3,min=0)
    enabled: BoolProperty(name='Use Mark In Calibration',description='Include this marker mark from the current image in the solve. Turning it off keeps its position saved and does not affect other images',default=True)


def image_edit_name_get(self):
    from .image_actions import editable_image_name
    return editable_image_name(self)


def image_name_set(self,value):
    from .image_actions import rename
    rename(self,value,'images')


def marker_name_set(self,value):
    from .image_actions import rename
    rename(self,value,'points')


class IRImage(bpy.types.PropertyGroup):
    uid: StringProperty()
    name: StringProperty(get=lambda self:self.get('name',''),set=image_name_set)
    edit_name: StringProperty(name='Image Name',description='Rename the image label; its extension and source file are preserved',get=image_edit_name_get,set=image_name_set)
    horizontal_flipped: BoolProperty(default=False,options={'HIDDEN'})
    path: StringProperty(description='Source image path; may be relative to the blend file')
    image: PointerProperty(type=bpy.types.Image)
    source_image: PointerProperty(type=bpy.types.Image)
    source_width: IntProperty()
    source_height: IntProperty()
    lens_canvas_factor: FloatProperty(default=1,min=.000001)
    width: IntProperty()
    height: IntProperty()
    lens_mode: EnumProperty(name='Lens Mode',items=[('UNKNOWN','Automatic','Estimate the lens from matching marks'),('APPROXIMATE','Approximate','Refine an initial lens estimate'),('KNOWN','Known / Fixed','Keep a trusted lens value fixed')],default='UNKNOWN')
    lens: FloatProperty(name='Lens (35mm Equivalent)',description='35mm equivalent: starting estimate in Approximate mode, fixed value in Known mode',default=50,min=3,max=1000)
    lens_source: StringProperty(default='No lens metadata; automatic calibration available')
    enabled: BoolProperty(name='Include Image In Solve',description='Include this image in the reconstruction solve. Turning it off keeps the image and all its marks saved',default=True)


class IRPoint(bpy.types.PropertyGroup):
    locked: BoolProperty(name='Lock Marker',description='Prevent adding, moving or removing image placements for this marker',default=False)
    uid: StringProperty()
    name: StringProperty(get=lambda self:self.get('name',''),set=marker_name_set,description='Use this marker for the same physical point in every image. Click to place; drag for precision; right-click an existing mark to select')
    enabled: BoolProperty(name='Include Marker In Solve',description='Include this marker across all images. Turning it off excludes all its marks from solving, but keeps every placement saved for re-enabling',default=True)
    checkpoint: BoolProperty(options={'HIDDEN'},default=False)  # Legacy file migration only.


def sync_selected_camera(s,context):
    if not context or not context.window_manager or not 0<=s.image_index<len(s.images):return
    scene=s.id_data
    if scene!=context.scene:return
    views=[];fixed=set()
    for window in context.window_manager.windows:
        if window.scene!=scene:continue
        for area in window.screen.areas:
            if area.type!='VIEW_3D':continue
            space=area.spaces.active
            regions=list(space.region_quadviews) or [space.region_3d]
            if any(r and r.view_perspective=='CAMERA' for r in regions):
                from .project_views import follows_editor
                if not follows_editor(window.screen,area):fixed.add(area.as_pointer())
                views.append((area,space))
    if not views:return
    result=current_solution(s)
    if not result:return
    uid=s.images[s.image_index].uid
    camera=next((o for o in generated_objects(scene) if o.type=='CAMERA' and o.get('ir_image_id')==uid and o.get('ir_fingerprint')==result['fingerprint']),None)
    if camera is None:return
    from .camera_link import align_frame,remember
    align_frame(scene,camera)
    if any(not space.use_local_camera for _,space in views):scene.camera=camera
    for area,space in views:
        if space.use_local_camera and area.as_pointer() not in fixed:space.camera=camera
        area.tag_redraw()
    remember(scene)


def show_selected(self,context):
    if not context or not context.window_manager or not 0<=self.image_index<len(self.images):return
    from .workflow import capture_image_view,restore_image_view,follow_selected
    for window in context.window_manager.windows:
        if window.scene!=self.id_data:continue
        for area in window.screen.areas:
            if area.type!='IMAGE_EDITOR':continue
            region=next((r for r in area.regions if r.type=='WINDOW'),None)
            if region is None:continue
            with context.temp_override(window=window,area=area,region=region):
                view=capture_image_view(context)
                zoom=context.space_data.zoom[0]
                context.space_data.image=self.images[self.image_index].image
                restore_image_view(context,view)
                if self.follow_feature:follow_selected(context,zoom)
            area.tag_redraw()
    sync_selected_camera(self,context)


def follow_changed(self,context):
    if self.follow_feature and context and context.area and context.area.type=='IMAGE_EDITOR':
        from .workflow import follow_selected
        follow_selected(context)


def orientation_complete(s):
    from .axis_midlines import active,complete
    if active(s) and not complete(s):return False
    names={p.name for p in s.points}
    valid=lambda name: bool(name and name in names)
    if s.floor_method=='GUIDES':
        if not s.floor_guide_image:return False
    elif s.floor_method=='RECTANGLE':
        if not all(valid(getattr(s,'floor_'+k)) for k in 'abcd'):return False
    elif s.floor_defined:
        if not all(valid(getattr(s,k)) for k in ('floor_a','floor_b','floor_c')):return False
    elif not active(s) and not all(valid(getattr(s,k)) for k in ('axis_a','axis_b')):
        return False
    if not axis_midpoint_active(s) and s.origin_count not in {'0','1'}:
        if not all(valid(getattr(s,k)) for k in ('origin','origin_2','origin_3','origin_4')[:int(s.origin_count)]):return False
    return True


def ground_adjusted(self,context):
    from .rectangle_floor import reorder_slots
    reorder_slots(self)
    if not self.solution or not orientation_complete(self):return
    try:
        from .orientation import apply
        payload=project(self)
        payload['axes']['enabled']=True
        result=apply(json.loads(self.solution),payload)
    except (ValueError,KeyError):
        # Keep the last valid result while references or guides are incomplete.
        if context:redraw(context)
        return
    self.use_axes=True
    self.solution=json.dumps(result,allow_nan=False)
    self.status='Orientation preview updated. Create / Update Reconstruction to refresh 3D objects.'
    if context:redraw(context)


def floor_normal_changed(self,context):
    if (self.floor_defined or self.floor_method=='NONE') and self.axis_direction==self.floor_normal:
        self.axis_direction=next(axis for axis in 'XYZ' if axis!=self.floor_normal)
    ground_adjusted(self,context)


def floor_method_changed(self,context):
    floor_markers_changed(self,context)


def floor_markers_changed(self,context):
    if self.floor_method!='MARKERS' and self.ground_shape=='TRIANGLE':self.ground_shape='SQUARE'
    if self.floor_method!='RECTANGLE' and self.ground_shape=='RECTANGLE':self.ground_shape='SQUARE'
    # Apply complete references immediately; incomplete edits keep the last result.
    if (self.floor_defined or self.floor_method=='NONE') and self.axis_direction==self.floor_normal:
        self.axis_direction=next(axis for axis in 'XYZ' if axis!=self.floor_normal)
    ground_adjusted(self,context)


def preset_get(self):
    # Existing projects with non-default numbers retain them automatically.
    return 1 if self.get('custom_solve',False) or abs(self.threshold-3)>1e-6 or abs(self.min_angle-1)>1e-6 else 0

def preset_set(self,value):
    self['custom_solve']=bool(value)
    if value==0:
        self.threshold=3.0
        self.min_angle=1.0


class IRSettings(bpy.types.PropertyGroup):
    canvas_width: IntProperty(default=0,min=0)
    canvas_height: IntProperty(default=0,min=0)
    marker_column_lock: BoolProperty(name='Lock',description='Show this column in the marker list; hiding it does not change marker settings',default=True)
    marker_column_include: BoolProperty(name='Include In Solve',description='Show this column in the marker list; hiding it does not change marker settings',default=True)
    marker_column_error: BoolProperty(name='Reprojection Error',description='Show this column in the marker list; hiding it does not change marker settings',default=True)
    marker_column_views: BoolProperty(name='View Count',description='Show this column in the marker list; hiding it does not change marker settings',default=True)

    solve_preset: EnumProperty(name='Solve Mode',description='Progressive relaxes solver tolerance after unsuccessful searches; Custom keeps your solver settings',items=[('DEFAULT','Progressive (Recommended)','Start at 3 pixels and relax after unsuccessful searches within a shared two-minute budget',0),('CUSTOM','Custom','Use a fixed solver tolerance and minimum view angle',1)],get=preset_get,set=preset_set)
    open_photos: BoolProperty(description='Import and enable the images used for this project',default=True)
    show_thumbnails: BoolProperty(name='Show Image Thumbnails',description='Show a movable image strip. Drag its header to move, long edge to show more images, or corner to enlarge thumbnails. Scroll over it to browse',default=True)
    thumbnail_orientation: EnumProperty(name='Thumbnail Layout',items=[('HORIZONTAL','Horizontal','Start at the bottom; restore the saved horizontal layout'),('VERTICAL','Vertical','Start on the left; restore the saved vertical layout')],default='HORIZONTAL')
    thumbnail_horizontal: FloatVectorProperty(size=4,default=(.5,0,940,140),options={'HIDDEN'})
    thumbnail_vertical: FloatVectorProperty(size=4,default=(0,.5,600,140),options={'HIDDEN'})
    thumbnail_horizontal_custom: BoolProperty(default=False,options={'HIDDEN'})
    thumbnail_vertical_custom: BoolProperty(default=False,options={'HIDDEN'})
    open_lens: BoolProperty(description='Optional lens estimates for the selected image. Automatic mode needs no lens information',default=False)
    open_features: BoolProperty(description='Match the same physical point across images. Click to place, drag for precision, and right-click a mark to select it',default=False)
    open_calibration: BoolProperty(description='Fit cameras and marker positions. Default settings are a useful starting point; Custom exposes tolerance and minimum view angle',default=False)
    open_scale: BoolProperty(description='Optional after solving: use a real distance between two reconstructed markers to set size, without recalibrating',default=False)
    open_orientation: BoolProperty(description='Optional after solving: set floor, axis direction and origin, then Apply Orientation. Opening this section does not apply anything',default=False)
    open_floor: BoolProperty(description='Three non-collinear reconstructed markers define a floor plane. Select its normal axis and optional height offset',default=False)
    open_axes: BoolProperty(description='The line from Axis start to Axis end defines a positive axis; with a floor, the line is projected onto that floor',default=False)
    open_origin: BoolProperty(description='Choose one marker or an average of markers. With a floor, the origin projects onto it; automatic origin can move along the floor',default=False)
    open_results: BoolProperty(description='Inspect image fitting errors and generate Blender cameras and reference empties. Low image error alone does not guarantee measurement accuracy',default=False)
    open_display: BoolProperty(description='Editor-only display controls; these do not change calibration',default=False)
    session_id: StringProperty()
    images: CollectionProperty(type=IRImage)
    points: CollectionProperty(type=IRPoint)
    observations: CollectionProperty(type=IRObservation)
    image_index: IntProperty(min=0,update=show_selected)
    point_index: IntProperty(min=0,update=follow_changed)
    drag_magnifier: BoolProperty(name='Magnifier While Dragging',description='Show a magnified image patch and precise crosshair while placing a marker',default=True)
    follow_feature: BoolProperty(name='Follow Selected Marker',description='Keep the selected marker centred when changing images or markers, preserving zoom. Images without that marker keep the current view',default=False,update=follow_changed)
    open_color_thresholds: BoolProperty(name='Color Thresholds',description='Show display-only calibration color thresholds',default=False)
    color_good: FloatProperty(name='Good Threshold (Pixels)',description='Display colors only: green at or below this error. Does not affect solving; larger thresholds can hide large errors',default=3,min=.01,soft_max=100,precision=2,get=color_good_get,set=color_good_set)
    color_poor: FloatProperty(name='Poor Threshold (Pixels)',description='Display colors only: amber up to this error, red above. Must exceed Good Threshold. Does not affect solving',default=6,min=.02,soft_max=100,precision=2,get=color_poor_get,set=color_poor_set)
    threshold: FloatProperty(name='Solve Tolerance (Pixels)',description='Custom calibration acceptance and robust fitting tolerance; independent of display colors',default=3,min=.25,max=100)
    min_angle: FloatProperty(name='Minimum View Angle (Degrees)',description='Minimum angle between viewing rays used to reconstruct a marker. Very small angles give unreliable depth; raising this may reject markers',default=1,min=.1,max=15)
    lens_confirmed: BoolProperty(name='Image Preparation Checked',description='Use upright perspective images; no fisheye or panoramas. Lens estimation assumes centred images and no distortion')
    use_scale: BoolProperty(name='Set A Known Distance')
    scale_a: StringProperty(name='First Marker')
    scale_b: StringProperty(name='Second Marker')
    distance: FloatProperty(name='Known Distance',description='Real distance between the two reconstructed markers, in scene units. Apply Scale changes size without improving shape or recalibrating',default=1,min=.000001,subtype='DISTANCE',unit='LENGTH')
    use_axes: BoolProperty(name='Set Origin, Axis And Floor')
    axis_method: EnumProperty(name='Heading From',items=[('MARKERS','Two Markers','Direction between two markers'),('MIDPOINTS','Two Line Midpoints','Direction between midpoints of two lines defined by four markers')],default='MARKERS',update=ground_adjusted)
    axis_line_a: StringProperty(name='Line 1 Start',update=ground_adjusted)
    axis_line_b: StringProperty(name='Line 1 End',update=ground_adjusted)
    axis_line_c: StringProperty(name='Line 2 Start',update=ground_adjusted)
    axis_line_d: StringProperty(name='Line 2 End',update=ground_adjusted)
    axis_a: StringProperty(name='Axis Start',update=ground_adjusted)
    axis_b: StringProperty(name='Axis End',update=ground_adjusted)
    axis_direction: EnumProperty(name='Align Line To',items=[(v,v,'Positive '+v+' direction from start to end') for v in ('X','Y','Z')],default='X',update=floor_normal_changed)
    axis_reverse: BoolProperty(name='Reverse Axis Direction',description='Reverse the positive direction of the two-marker axis; updates an applied orientation immediately',update=ground_adjusted)
    # Legacy flag retained for file/script compatibility; references now define usage.
    use_floor: BoolProperty(name='Define Floor With Three Markers',update=floor_normal_changed)
    floor_method: EnumProperty(name='Floor Method',items=[('NONE','None','Orient with two axis markers without a floor constraint',2),('MARKERS','Three Markers','Define the floor through three reconstructed markers',0),('RECTANGLE','Four Corners','Fit a floor through four ordered rectangle corners',3),('GUIDES','Direction Axes','Use two pairs of parallel edges in one calibrated image to define floor tilt',1)],default='MARKERS',update=floor_method_changed)
    floor_guide_swap: BoolProperty(name='Swap Axes',description='Swap floor-plane axis assignments without moving the guides',update=ground_adjusted)
    floor_guide_reverse_a: BoolProperty(name='Reverse Axis A',description='Reverse direction A and the derived floor normal',update=ground_adjusted)
    floor_guide_reverse_b: BoolProperty(name='Reverse Axis B',description='Reverse direction B and the derived floor normal',update=ground_adjusted)
    floor_guide_image: StringProperty(options={'HIDDEN'})
    floor_guide_points: FloatVectorProperty(size=16,default=(.19,.26,.51,.34,.235,.595,.515,.555,.58,.34,.82,.26,.575,.555,.775,.595))
    floor_guide_links: StringProperty(default='["", "", "", "", "", "", "", ""]',options={'HIDDEN'})
    floor_guide_edit: BoolProperty(name='Edit Floor Axes',description='Drag floor handles instead of placing marks. Drop near a mark to link; hold Alt to keep an endpoint free',default=False)
    floor_guide_endpoint: EnumProperty(name='Endpoint',items=[(str(i),('A' if i<4 else 'B')+str(i%4+1),'Choose a guide endpoint') for i in range(8)],default='0')
    floor_guide_snap: BoolProperty(name='Snap To Markers',default=True,description='Link guide endpoints to nearby marks when released; Alt temporarily disables snapping')
    floor_anchor: StringProperty(name='Floor Height Marker',description='Optional reconstructed marker the floor passes through before applying its height offset; blank uses the reconstructed marker centre',update=ground_adjusted)
    floor_tilt: FloatProperty(name='Floor Tilt',description='Rotate around the selected alignment axis without changing its direction',subtype='ANGLE',unit='ROTATION',default=0,soft_min=-math.pi,soft_max=math.pi,update=ground_adjusted)
    floor_defined: BoolProperty(get=lambda self: self.floor_method in {'GUIDES','RECTANGLE'} or (self.floor_method=='MARKERS' and bool(self.floor_a or self.floor_b or self.floor_c)))
    floor_normal: EnumProperty(name='Floor Normal Axis',items=[(v,v,'Floor perpendicular to '+v) for v in ('X','Y','Z')],default='Z',update=floor_normal_changed)
    floor_height: FloatProperty(name='Floor Height Offset',description='Move the floor along its positive normal from its marker references or guide height anchor',default=0,unit='LENGTH',update=ground_adjusted)
    origin_offset: FloatVectorProperty(name='Origin Along Floor',description='Move an unassigned origin along the floor from its triangle centre',size=3,default=(0,0,0),unit='LENGTH',update=ground_adjusted)
    show_ground: BoolProperty(name='Show Floor Viewer',default=True)
    ground_opacity: FloatProperty(name='Floor Opacity',default=.12,min=0,max=.6,subtype='FACTOR')
    ground_size: FloatProperty(name='Size',description='Width or diameter multiplier relative to the local floor reference; changes only the viewer',default=1,min=.05,max=10)
    open_floor_extra: BoolProperty(name='Extra Settings',default=False)
    ground_length: FloatProperty(name='Length',description='Viewer length along the first floor axis, relative to the local floor reference',min=.05,max=10,get=lambda s:s.get('ground_length',s.ground_size),set=lambda s,v:s.__setitem__('ground_length',v))
    ground_width: FloatProperty(name='Width',description='Viewer width along the second floor axis, relative to the local floor reference',min=.05,max=10,get=lambda s:s.get('ground_width',s.ground_size),set=lambda s,v:s.__setitem__('ground_width',v))
    ground_viewer_offset: FloatVectorProperty(name='Viewer Offset',description='Move only the floor viewer along the floor; does not change calibration',size=3,default=(0,0,0),subtype='TRANSLATION',unit='LENGTH')
    ground_viewer_height: FloatProperty(name='Height',description='Height multiplier relative to the local floor reference; independent of Size and does not change calibration',default=1,min=.01,max=10)
    ground_shape: EnumProperty(name='Floor Overlay Shape',items=[('SQUARE','Plane','Adjustable plane around the floor reference centre'),('TRIANGLE','Triangle','Exact three-marker floor triangle, following the floor height offset'),('CUBE','Cube','Box with highlighted floor-contact face'),('CYLINDER','Cylinder','Cylinder with highlighted floor-contact face'),('RECTANGLE','Bounds','Four selected corners projected onto the floor, labeled A–D')],default='SQUARE')
    floor_a: StringProperty(name='Floor A',description='Select three distinct reconstructed markers to define the floor. Complete selections update orientation automatically',update=floor_markers_changed)
    floor_b: StringProperty(name='Floor B',description='Select three distinct reconstructed markers to define the floor. Complete selections update orientation automatically',update=floor_markers_changed)
    floor_c: StringProperty(name='Floor C',description='Select three distinct reconstructed markers to define the floor. Complete selections update orientation automatically',update=floor_markers_changed)
    floor_d: StringProperty(name='Floor D',description='Fourth corner of the rectangle, ordered A, B, C, D',update=floor_markers_changed)
    rectangle_heading: EnumProperty(name='Heading From',items=[('CORNERS','Two Corners','Direction from one rectangle corner to another'),('MIDPOINTS','Opposite Edge Midpoints','Direction between the midpoints of opposite rectangle edges')],default='CORNERS',update=ground_adjusted)
    rectangle_start: EnumProperty(name='Start Corner',items=[(k,k,'Corner '+k) for k in 'ABCD'],default='A',update=ground_adjusted)
    rectangle_end: EnumProperty(name='End Corner',items=[(k,k,'Corner '+k) for k in 'ABCD'],default='B',update=ground_adjusted)
    rectangle_edges: EnumProperty(name='Edges',items=[('AB_CD','A–B to C–D','Connect the midpoints of edges A–B and C–D'),('BC_DA','B–C to D–A','Connect the midpoints of edges B–C and D–A')],default='AB_CD',update=ground_adjusted)

    flip_floor: BoolProperty(name='Flip Floor Up Direction',description='Reverse the floor normal; updates an applied orientation immediately',update=ground_adjusted)
    axis_midpoint_origin: BoolProperty(name='Use Axis Midpoint as Origin',description='Use the midpoint of the two axis markers projected onto the floor as origin; preserve the separate Origin settings',default=False,update=ground_adjusted)
    origin: StringProperty(name='Origin Marker',description='Optional reconstructed marker for the origin. With a floor, projects onto the floor; blank uses the floor centre or the axis midpoint',update=ground_adjusted)
    origin_count: EnumProperty(name='Origin Markers',items=[('0','None (Default)','Use the floor center, or axis midpoint without a floor; ignore saved origin markers and offsets',4),('1','Single Marker','Use one marker, or leave blank for the floor centre (axis midpoint without a floor)',0),('2','Average Of 2','Use the midpoint of two distinct reconstructed markers',1),('3','Average Of 3','Use the centroid of three distinct reconstructed markers',2),('4','Average Of 4','Use the centroid of four distinct reconstructed markers',3)],default='0',update=ground_adjusted)
    origin_2: StringProperty(name='Origin Marker 2',update=ground_adjusted)
    origin_3: StringProperty(name='Origin Marker 3',update=ground_adjusted)
    origin_4: StringProperty(name='Origin Marker 4',update=ground_adjusted)
    axis_x: StringProperty(name='+X Marker')
    axis_plane: StringProperty(name='Floor Marker On +Y Side')
    solution: StringProperty()
    status: StringProperty(default='Import images to begin.')
    show_details: BoolProperty(name='Solve Settings')
    show_off_cam: BoolProperty(name='Show Off-Cam Markers',description='Faint circles show reconstructed markers not placed in this image. Colors reflect overall marker error, not error in this view. Edge arrows indicate projections outside the image; occlusion is not tested',default=True)
    show_epipolar: BoolProperty(name='Epipolar Guides',description='Show yellow matching lines for the selected marker using the existing valid calibration. Lines guide placement; they do not solve new points',default=False)
    relink_report: StringProperty(options={'SKIP_SAVE'})
    show_overlays: BoolProperty(name='Show Markers',description='Show matching marks and error lines. Green: within Good Threshold; yellow: up to Poor Threshold; red: above or excluded; white: not evaluated or disabled. Right-click a mark to select it',default=True)
    selection_locked: BoolProperty(name='Protect Generated Objects From Selection',default=True)


def state(context):
    return context.scene.image_reconstruction


def selected(s):
    image=s.images[s.image_index] if 0<=s.image_index<len(s.images) else None
    point=s.points[s.point_index] if 0<=s.point_index<len(s.points) else None
    observation=next((o for o in s.observations if image and point and o.image_id==image.uid and o.point_id==point.uid),None)
    return image,point,observation


def project(s,include_orientation=True):
    from .image_canvas import solver_metadata
    pid=lambda name: next((p.uid for p in s.points if p.name==name),'')
    disabled={p.uid for p in s.points if not p.enabled}
    return dict(version=1,images=[dict(**solver_metadata(i),**({'horizontal_flipped':True} if i.horizontal_flipped else {}),id=i.uid,name=i.name,path=bpy.path.abspath(i.path),width=i.width,height=i.height,lens_mode=i.lens_mode,focal_px=i.lens*i.lens_canvas_factor*math.hypot(i.width,i.height)/math.hypot(36,24),enabled=i.enabled) for i in s.images],points=[dict(id=p.uid,name=p.name,checkpoint=False) for p in s.points if p.enabled],observations=[dict(image_id=o.image_id,point_id=o.point_id,xy=[o.x,o.y],enabled=o.enabled) for o in s.observations if o.point_id not in disabled],solve_mode='PROGRESSIVE' if s.solve_preset=='DEFAULT' else 'CUSTOM',threshold=s.threshold,min_angle=s.min_angle,scale=dict(enabled=s.use_scale,a=pid(s.scale_a),b=pid(s.scale_b),distance=s.distance),axes=orientation_settings(s,pid) if include_orientation else {})


def axis_midpoint_active(s):
    from .axis_midlines import active,complete
    if active(s):return bool(s.axis_midpoint_origin and complete(s))
    names={p.name for p in s.points}
    if s.floor_method=='RECTANGLE':
        ready=all(getattr(s,'floor_'+k) in names and getattr(s,'floor_'+k) for k in 'abcd')
        return bool(s.axis_midpoint_origin and ready and (s.rectangle_heading=='MIDPOINTS' or s.rectangle_start!=s.rectangle_end))
    return bool(s.axis_midpoint_origin and s.floor_method!='GUIDES' and s.axis_a and s.axis_b and s.axis_a in names and s.axis_b in names)


def orientation_settings(s,pid):
    # Keep saved legacy projects' inputs/fingerprints intact until new controls
    # are filled. Their old three-feature orientation continues to work.
    if not (s.floor_method=='MARKERS' and s.axis_method=='MIDPOINTS') and s.floor_method!='NONE' and not axis_midpoint_active(s) and s.origin_count=='1' and not s.axis_a and not s.axis_b and not s.floor_defined and (not s.use_axes or (s.axis_x and s.axis_plane)):
        return dict(enabled=s.use_axes,origin=pid(s.origin),x=pid(s.axis_x),plane=pid(s.axis_plane))
    axes=dict(version=2,enabled=s.use_axes,origin=pid(s.origin) or ('missing' if s.origin else ''),a=pid(s.axis_a),b=pid(s.axis_b),axis=s.axis_direction,reverse=s.axis_reverse,floor=s.floor_defined,floor_a=pid(s.floor_a),floor_b=pid(s.floor_b),floor_c=pid(s.floor_c),flip_floor=s.flip_floor)
    if s.origin_count not in {'0','1'}:
        axes['origins']=[pid(getattr(s,prop)) for prop in ('origin','origin_2','origin_3','origin_4')[:int(s.origin_count)]]
    if s.floor_defined:
        axes.update(floor_normal=s.floor_normal,floor_height=s.floor_height,origin_offset=list(s.origin_offset))
    if s.floor_method=='GUIDES':
        from .floor_guides import settings_payload
        planar=[axis for axis in 'XYZ' if axis!=s.floor_normal]
        axes.update(a='',b='',axis=planar[int(s.floor_guide_swap)],reverse=False,guide_reverse_a=s.floor_guide_reverse_a,guide_reverse_b=s.floor_guide_reverse_b)
        axes.update(floor_method='GUIDES',floor_guides=settings_payload(s),floor_anchor=pid(s.floor_anchor) or ('missing' if s.floor_anchor else ''))
    if s.floor_method=='RECTANGLE':
        axes.update(floor_method='RECTANGLE',floor_d=pid(s.floor_d),a='',b='',
                    rectangle_heading=s.rectangle_heading,rectangle_start=s.rectangle_start,
                    rectangle_end=s.rectangle_end,rectangle_edges=s.rectangle_edges)
    if s.floor_method=='NONE':
        axes.update(floor_method='NONE',viewer_normal=s.floor_normal,floor_a='',floor_b='',floor_c='',floor_tilt=s.floor_tilt,floor_height=s.floor_height)
    if s.floor_method=='MARKERS' and s.axis_method=='MIDPOINTS':
        from .axis_midlines import FIELDS
        axes.update(axis_method='MIDPOINTS',axis_lines=[pid(getattr(s,k)) for k in FIELDS],a='',b='')
    if s.origin_count=='0':
        axes['origin']=''
        axes.pop('origins',None)
        axes.pop('origin_offset',None)
    if axis_midpoint_active(s):
        axes['axis_midpoint_origin']=True
        axes['origin']=''
        axes.pop('origins',None)
        axes.pop('origin_offset',None)
    return axes

class IR_OT_orientation(bpy.types.Operator):
    bl_idname='image_reconstruction.apply_orientation'
    bl_label='Apply Orientation'
    bl_description='Update solved camera and marker orientation without recalibrating; then Create / Update to refresh 3D objects'
    bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        s=state(context)
        previous=s.use_axes
        try:
            s.use_axes=True
            from .orientation import apply
            if not s.solution:raise ValueError('Solve the images first.')
            result=apply(json.loads(s.solution),project(s))
            s.solution=json.dumps(result,allow_nan=False)
            s.status='Orientation applied. Create / Update Reconstruction to refresh the 3D objects.'
            redraw(context)
            return {'FINISHED'}
        except Exception as exc:
            s.use_axes=previous
            return notify_error(self,s,_ir_iface(exc))


class IR_OT_reset_orientation(bpy.types.Operator):
    bl_idname='image_reconstruction.reset_orientation'
    bl_label='Reset Orientation'
    bl_description='Return to the stored calibration orientation, preserving scale and orientation selections; no recalibration'
    bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        s=state(context); previous=s.use_axes
        try:
            from .orientation import apply
            if not s.solution:raise ValueError('Solve the images first.')
            s.use_axes=False
            result=apply(json.loads(s.solution),project(s))
            s.solution=json.dumps(result,allow_nan=False)
            s.status='Orientation reset. Create / Update Reconstruction to refresh 3D objects.'
            redraw(context)
            return {'FINISHED'}
        except Exception as exc:
            s.use_axes=previous
            return notify_error(self,s,_ir_iface(exc))


class IR_OT_scale(bpy.types.Operator):
    bl_idname='image_reconstruction.apply_scale'
    bl_label='Apply Scale'
    bl_description='Set real-world size from two reconstructed markers, moving cameras and points together without recalibrating'
    bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        s=state(context); previous=s.use_scale
        try:
            from .orientation import apply_scale
            if not s.solution:raise ValueError('Solve the images first.')
            s.use_scale=True
            result=apply_scale(json.loads(s.solution),project(s))
            s.solution=json.dumps(result,allow_nan=False)
            s.status='Scale applied. Create / Update Reconstruction to refresh 3D objects.'
            redraw(context)
            return {'FINISHED'}
        except Exception as exc:
            s.use_scale=previous
            return notify_error(self,s,_ir_iface(exc))


def digest(s):
    return hashlib.sha256(json.dumps(project(s),sort_keys=True,allow_nan=False).encode()).hexdigest()


def current_solution(s):
    if not s.solution:
        return None
    result=json.loads(s.solution)
    return result if result['fingerprint']==digest(s) else None


def scene_solution_signature(result):
    payload={key:result[key] for key in ('fingerprint','points','cameras')}
    return hashlib.sha256(json.dumps(payload,sort_keys=True,allow_nan=False).encode()).hexdigest()


def reconstruction_pending(scene,result):
    if not result:return False
    s=scene.image_reconstruction
    objects=generated_objects(scene)
    if len(objects)!=len(result['points'])+len(result['cameras']):return True
    collections=[c for c in scene.collection.children if c.get('ir_session')==s.session_id]
    if len(collections)!=1:return True
    signature=collections[0].get('ir_solution_signature')
    if signature:return signature!=scene_solution_signature(result)
    # Older files already store the applied input fingerprint on generated objects.
    return any(o.get('ir_fingerprint')!=result['fingerprint'] for o in objects)


class IR_OT_solve_failure(bpy.types.Operator):
    bl_idname='image_reconstruction.solve_failure'
    bl_label='Solve Could Not Complete'
    bl_options={'INTERNAL'}
    message: StringProperty(options={'HIDDEN','SKIP_SAVE'})
    def get_page(self):return self.get('page',1)
    def set_page(self,value):
        from .overlap_diagnostics import dialog_lines
        self['page']=max(1,min(value,(len(dialog_lines(self.message.partition('Next steps:')[0].rstrip()))+13)//14))
    page: IntProperty(name='Page',min=1,get=get_page,set=set_page,options={'SKIP_SAVE'})
    def invoke(self,context,event):
        self.page=1
        return context.window_manager.invoke_props_dialog(self,width=620,confirm_text='OK')
    def draw(self,context):
        from .overlap_diagnostics import dialog_lines
        details,separator,suggestions=self.message.partition('Next steps:')
        lines=dialog_lines(details.rstrip())
        pages=max(1,(len(lines)+13)//14)
        page=min(self.page,pages)
        for line in lines[(page-1)*14:page*14]:
            self.layout.label(text=_ir_iface(line))
        if pages>1:
            row=self.layout.row(align=True)
            row.prop(self,'page',text='Details page')
            row.label(text=_ir_iface(f'{page} of {pages}'))
        if separator:
            self.layout.separator()
            self.layout.label(text='What you can do:',icon='INFO')
            for line in dialog_lines(suggestions.strip()):
                self.layout.label(text=_ir_iface(line))
    def execute(self,context):return {'FINISHED'}


def notify_error(operator,s,exc,*,solve_failure=False):
    if isinstance(exc,(ImportError,OSError)):
        message=str(exc)
        s.status=message
    elif solve_failure:
        s.status=''
        message=('Calibration failed.\n'
                 'Check your reference images and matching marker positions.\n'
                 'Use enough shared markers spread across different surfaces and depths,\n'
                 'or add more images with overlapping views.')
    else:
        message=str(exc)
        s.status=message
    operator.report({'ERROR'},_ir_iface(message))
    return {'CANCELLED'}



def redraw(context):
    for window in context.window_manager.windows:
        for area in window.screen.areas:
            area.tag_redraw()


class IR_OT_import(bpy.types.Operator,ImportHelper):
    bl_idname='image_reconstruction.import_photos'
    bl_label='Import Images'
    bl_options={'REGISTER','UNDO'}
    files: CollectionProperty(type=bpy.types.OperatorFileListElement)
    directory: StringProperty(subtype='DIR_PATH')
    filter_glob: StringProperty(default='*.jpg;*.jpeg;*.png;*.tif;*.tiff',options={'HIDDEN'})

    def execute(self,context):
        s=state(context)
        try:
            from PIL import Image
            paths=[Path(self.directory)/f.name for f in self.files] if self.files else [Path(self.filepath)]
            if len(paths)+len(s.images)>24:
                raise ValueError('This version supports up to 24 images per scene.')
            existing={os.path.normcase(os.path.realpath(bpy.path.abspath(i.path))) for i in s.images}
            prepared=[]
            for path in paths:
                if os.path.normcase(os.path.realpath(path)) in existing:
                    continue
                with Image.open(path) as im:
                    w,h=im.size
                    if w<64 or h<64 or w*h>100_000_000:
                        raise ValueError(f'{path.name}: use an image between 64 pixels per side and 100 megapixels.')
                    exif=im.getexif()
                    if exif.get(274,1)!=1:
                        raise ValueError(f'{path.name}: export an upright PNG/JPEG with rotation baked in, then import it. This avoids mismatched EXIF/image coordinates.')
                    lens=exif.get(41989)
                    # Most cameras store the 35 mm equivalent in the EXIF sub-IFD.
                    if lens is None:
                        try:
                            lens=exif.get_ifd(34665).get(41989)
                        except (KeyError,TypeError):
                            lens=None
                    lens=float(lens) if lens else 50.
                    if not 3<=lens<=1000:
                        lens=50.
                    source='EXIF 35 mm equivalent; verify crop' if exif.get(41989) or lens!=50 else 'No lens metadata; automatic calibration available'
                prepared.append((path,w,h,lens,source))
            # Image decoding is completed before adding project records.
            loaded=[]
            for path,w,h,lens,source in prepared:
                image=bpy.data.images.load(str(path),check_existing=True)
                if tuple(image.size)!=(w,h):
                    raise ValueError(f'{path.name}: Blender image dimensions differ from the file. Reload/export the image first.')
                loaded.append((path,w,h,lens,source,image))
            from .image_canvas import establish,pending
            establish(s)  # Freeze the existing canvas before adding new images.
            for path,w,h,lens,source,image in loaded:
                item=s.images.add()
                item.uid=uuid.uuid4().hex
                item.name=path.name
                item.path=str(path.resolve())
                item.width=w; item.height=h
                item.lens=lens; item.lens_source=source
                item.image=image
            establish(s)
            s.lens_confirmed=False
            s.status='Match Image Canvases before placing markers.' if pending(s) else f'Imported {len(loaded)} images. Place matching markers across views.'
            if not s.session_id:
                s.session_id=uuid.uuid4().hex
            return {'FINISHED'}
        except Exception as exc:
            return notify_error(self,s,_ir_iface(exc))


class IR_OT_show_photo(bpy.types.Operator):
    bl_idname='image_reconstruction.show_photo'
    bl_label='Open Selected Image'
    def execute(self,context):
        s=state(context); image,_,_=selected(s)
        if not image or not image.image or not context.area:
            return notify_error(self,s,_ir_iface('Select an imported image first.'))
        context.area.type='IMAGE_EDITOR'
        context.area.spaces.active.image=image.image
        context.area.spaces.active.show_region_ui=True
        return {'FINISHED'}


class IR_OT_remove_photo(bpy.types.Operator):
    bl_idname='image_reconstruction.remove_photo'
    bl_label='Remove Image'
    bl_description='Remove this image and its marks from the project. Its image data stays in the blend file; source files are kept'
    bl_options={'REGISTER','UNDO'}
    uid: StringProperty(options={'HIDDEN'})
    def execute(self,context):
        s=state(context)
        entries=s.images
        active_uid=entries[s.image_index].uid if 0<=s.image_index<len(entries) else None
        target=next((n for n,p in enumerate(entries) if p.uid==self.uid),-1) if self.uid else s.image_index
        image=entries[target] if 0<=target<len(entries) else None
        if image:
            removed_image=image.image
            uid=image.uid
            for index in range(len(s.observations)-1,-1,-1):
                if s.observations[index].image_id==uid:
                    s.observations.remove(index)
            s.images.remove(target)
            s.image_index=next((n for n,p in enumerate(entries) if p.uid==active_uid),max(0,min(target,len(entries)-1)))
            if not entries and context.area and context.area.type=='IMAGE_EDITOR' and context.space_data.image==removed_image:
                context.space_data.image=None
            if removed_image:removed_image.use_fake_user=True
        redraw(context)
        return {'FINISHED'}


class IR_OT_remove_all_photos(bpy.types.Operator):
    bl_idname='image_reconstruction.remove_all_photos'
    bl_label='Remove All Images'
    bl_description='Remove all images and marks from this project. Image data stays in the blend file; source files are kept'
    bl_options={'REGISTER','UNDO'}

    @classmethod
    def poll(cls,context):
        return bool(context.scene and state(context).images) and not any(j['thread'].is_alive() for j in _jobs)

    def invoke(self,context,event):
        return context.window_manager.invoke_confirm(self,event,message='Remove all images from this project? Image data and source files are kept.',confirm_text='Remove All Images')

    def execute(self,context):
        s=state(context)
        removed={i.image for i in s.images if i.image}
        s.images.clear();s.observations.clear();s.image_index=0
        for window in context.window_manager.windows:
            if window.scene!=context.scene:continue
            for area in window.screen.areas:
                if area.type=='IMAGE_EDITOR' and area.spaces.active.image in removed:
                    area.spaces.active.image=None
        for image in removed:image.use_fake_user=True
        s.status='All project images removed. Image data, marker definitions and source files kept.'
        redraw(context)
        return {'FINISHED'}


class IR_OT_remove_all_points(bpy.types.Operator):
    bl_idname='image_reconstruction.remove_all_points'
    bl_label='Delete All Markers'
    bl_description='Delete every marker and its marks from all images in this project. Images and existing 3D objects are kept'
    bl_options={'REGISTER','UNDO'}

    @classmethod
    def poll(cls,context):
        return bool(context.scene and state(context).points) and not any(j['thread'].is_alive() for j in _jobs)

    def invoke(self,context,event):
        return context.window_manager.invoke_confirm(self,event,message='Delete all markers and their marks across every image in this project?',confirm_text='Delete All Markers')

    def execute(self,context):
        s=state(context)
        s.use_axes=False;s.use_scale=False
        s.points.clear();s.observations.clear();s.point_index=0
        for name in ('scale_a','scale_b','axis_a','axis_b','axis_line_a','axis_line_b','axis_line_c','axis_line_d','axis_x','axis_plane','floor_a','floor_b','floor_c','floor_d','floor_anchor','origin','origin_2','origin_3','origin_4'):
            setattr(s,name,'')
        s.status='All markers deleted. Images kept. Add markers and solve again.'
        redraw(context)
        return {'FINISHED'}


class IR_OT_add_point(bpy.types.Operator):
    bl_idname='image_reconstruction.add_point'
    bl_label='Add Marker'
    bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        s=state(context)
        if len(s.points)>=500:
            return notify_error(self,s,_ir_iface('This version supports up to 500 markers.'))
        from .calibration_guides import capture
        capture(s)
        point=s.points.add(); point.uid=uuid.uuid4().hex
        n=len(s.points)
        while any(p.name==f'Marker {n:02d}' for p in list(s.points)[:-1]):
            n+=1
        point.name=f'Marker {n:02d}'
        s.point_index=len(s.points)-1
        return {'FINISHED'}


class IR_OT_remove_point(bpy.types.Operator):
    bl_idname='image_reconstruction.remove_point'
    bl_label='Delete Marker From Project'
    bl_description='Delete this marker and its marks in every image. To disable the marker while keeping its marks saved, use the toggle beside this button'
    bl_options={'REGISTER','UNDO'}
    uid: StringProperty(options={'HIDDEN'})
    def execute(self,context):
        s=state(context)
        entries=s.points
        active_uid=entries[s.point_index].uid if 0<=s.point_index<len(entries) else None
        target=next((n for n,p in enumerate(entries) if p.uid==self.uid),-1) if self.uid else s.point_index
        point=entries[target] if 0<=target<len(entries) else None
        if point:
            uid=point.uid
            for index in range(len(s.observations)-1,-1,-1):
                if s.observations[index].point_id==uid:
                    s.observations.remove(index)
            s.points.remove(target)
            s.point_index=next((n for n,p in enumerate(entries) if p.uid==active_uid),max(0,min(target,len(entries)-1)))
        redraw(context)
        return {'FINISHED'}


def all_markers_locked(s):
    return bool(s.points) and all(p.locked for p in s.points)


class IR_OT_lock_points(bpy.types.Operator):
    bl_idname='image_reconstruction.lock_points'
    bl_label='Lock All Markers'
    bl_description='Lock all marker placements, or unlock all when every marker is locked'
    bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,context):return bool(state(context).points)
    def execute(self,context):
        s=state(context);locked=not all_markers_locked(s)
        for point in s.points:point.locked=locked
        redraw(context)
        return {'FINISHED'}


class IR_OT_unmark(bpy.types.Operator):
    bl_idname='image_reconstruction.unmark'
    bl_label='Remove Mark From This Image'
    bl_description="Remove the selected marker's mark from this image only. The marker and its marks in other images are kept"
    bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        s=state(context); image,point,_=selected(s)
        if point and point.locked:return {'CANCELLED'}
        if image and point:
            for index in range(len(s.observations)-1,-1,-1):
                o=s.observations[index]
                if o.image_id==image.uid and o.point_id==point.uid:
                    s.observations.remove(index)
        redraw(context)
        return {'FINISHED'}


class IR_OT_mark(bpy.types.Operator):
    bl_idname='image_reconstruction.mark'
    bl_label='Place / Move Selected Marker'
    bl_description='Click the same physical marker in this image. Escape cancels; middle mouse and wheel still pan/zoom'
    bl_options={'REGISTER','UNDO','BLOCKING'}

    def invoke(self,context,event):
        s=state(context); image,point,_=selected(s)
        if point and point.locked:return {'CANCELLED'}
        if not image or not point or context.area.type!='IMAGE_EDITOR' or context.space_data.image!=image.image:
            return notify_error(self,s,_ir_iface('Open the selected image in the Image Editor and choose a marker first.'))
        self.image_id=image.uid; self.point_id=point.uid
        self.scene=context.scene
        self.area=context.area
        self.area.header_text_set(_ir_iface('Click the marker in the image \u2022 Esc/right-click cancels \u2022 Middle mouse/wheel to navigate'))
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self,context,event):
        if event.type in {'ESC','RIGHTMOUSE'}:
            self.area.header_text_set(None)
            return {'CANCELLED'}
        if event.type=='LEFTMOUSE' and event.value=='PRESS':
            s=state(context); image,point,_=selected(s)
            if not image or not point or point.locked or image.uid!=self.image_id or point.uid!=self.point_id or context.scene!=self.scene or self.area.type!='IMAGE_EDITOR' or self.area.spaces.active.image!=image.image:
                self.area.header_text_set(None)
                return {'CANCELLED'}
            region=next((r for r in self.area.regions if r.type=='WINDOW'),None)
            if not region:
                return {'PASS_THROUGH'}
            rx=event.mouse_x-region.x; ry=event.mouse_y-region.y
            if not (0<=rx<region.width and 0<=ry<region.height):
                return {'RUNNING_MODAL'}
            u,v=region.view2d.region_to_view(rx,ry)
            if not (0<=u<=1 and 0<=v<=1):
                self.report({'WARNING'},_ir_iface('Click inside the image.'))
                return {'RUNNING_MODAL'}
            o=next((o for o in s.observations if o.image_id==image.uid and o.point_id==point.uid),None)
            if o is None:
                o=s.observations.add(); o.image_id=image.uid; o.point_id=point.uid
            # Normalised image bounds describe pixel edges; solver coordinates
            # describe pixel centres. Clamp clicks in the outer half pixel.
            o.x=max(0,min(image.width-1,u*image.width-.5))
            o.y=max(0,min(image.height-1,(1-v)*image.height-.5))
            o.enabled=True
            self.area.header_text_set(None)
            redraw(context)
            return {'FINISHED'}
        return {'PASS_THROUGH'}


def continuation(s):
    saved=_solve_resumes.get(s.id_data.as_pointer())
    return saved[1] if saved and saved[0]==digest(s) else None


def remember_search(s,payload,resume):
    if resume is not None:
        from .solver import fingerprint
        _solve_resumes[s.id_data.as_pointer()]=(fingerprint(payload),resume)
    else:_solve_resumes.pop(s.id_data.as_pointer(),None)


def store_solved_result(s,result):
    from .orientation import apply,preserve_calibration
    # Make fresh projections available before resolving linked floor endpoints.
    s.solution=json.dumps(result,allow_nan=False)
    payload=project(s)
    if payload.get('axes',{}).get('version')==2:
        try:result=apply(result,payload)
        except ValueError as exc:result=preserve_calibration(result,payload,exc)
    s.solution=json.dumps(result,allow_nan=False)
    remember_search(s,payload,result.get('search_resume'))
    count=len(result['cameras']);total=sum(i.get('enabled',True) for i in payload['images'])
    if count<total:
        reason='Time limit reached' if result.get('search_stop')=='time_limit' else 'Remaining images could not be calibrated'
        s.status=f"{count}/{total} images calibrated. {reason}. Fit RMS {result['rms_px']:.3f} px."
    else:s.status=f"Solved {count} cameras; fit RMS {result['rms_px']:.3f} px."
    if 'solve_elapsed_seconds' in result:
        from .solve_timing import format_elapsed
        s.status+=' '+_ir_iface('Solve time')+': '+format_elapsed(result['solve_elapsed_seconds'])+'.'
    if result.get('orientation_error'):s.status+=' Orientation needs attention; calibration preserved.'
    from .calibration_guides import capture
    capture(s)
    return json.loads(s.solution)


def solve_sync(s,continue_search=False):
    from .image_canvas import require_ready
    from .solver import solve
    from .solve_limits import SearchPaused
    require_ready(s)
    payload=project(s);resume=continuation(s) if continue_search else None
    if continue_search and resume is None:raise ValueError('The inputs changed or there is no paused search. Start Solve Reconstruction again.')
    remember_search(s,payload,None)
    try:result=solve(payload,time_limit=600,resume=resume)
    except SearchPaused as exc:
        remember_search(s,payload,exc.resume)
        raise
    return store_solved_result(s,result)


class IR_OT_solve(bpy.types.Operator):
    bl_idname='image_reconstruction.solve'
    bl_label='Solve Reconstruction'
    bl_description='Estimate cameras and marker positions from matching marks; review the image requirements before starting'
    interactive: BoolProperty(default=False,options={'HIDDEN','SKIP_SAVE'})
    continue_search: BoolProperty(default=False,options={'HIDDEN','SKIP_SAVE'})
    bl_options={'REGISTER','UNDO'}

    def execute(self,context):
        if self.interactive:return self.start_solver(context)
        s=state(context)
        try:
            solve_sync(s,self.continue_search)
            return {'FINISHED'}
        except Exception as exc:
            return notify_error(self,s,exc,solve_failure=True)

    def invoke(self,context,event):
        self.interactive=True
        return context.window_manager.invoke_props_dialog(self,width=420,confirm_text='Continue Trying' if self.continue_search else 'Solve')

    def draw(self,context):
        self.layout.label(text='Shared search budget: 10 minutes. Esc cancels; Continue Trying adds more time.')
        for line in ('Check your images before solving:',
                     'Use upright perspective images of the same rigid subject.',
                     'Match each marker to the same physical point.',
                     'Avoid fisheye, panoramas and heavily cropped images.',
                     'Automatic lens estimation needs no lens value.'):
            self.layout.label(text=_ir_iface(line))

    def start_solver(self,context):
        s=state(context)
        if any(j['thread'].is_alive() for j in _jobs):
            return notify_error(self,s,_ir_iface('A solver is already running. Wait for it to finish or cancel it.'),solve_failure=True)
        from .image_canvas import require_ready
        try:require_ready(s)
        except ValueError as exc:return notify_error(self,s,exc,solve_failure=True)
        payload=project(s)
        resume=continuation(s) if self.continue_search else None
        if self.continue_search and resume is None:return notify_error(self,s,_ir_iface('The inputs changed or there is no paused search. Start Solve Reconstruction again.'),solve_failure=True)
        budget=600
        remember_search(s,payload,None)
        job=dict(cancel=threading.Event(),progress='Starting numerical solver\u2026',result=None,error=None)
        def work():
            try:
                from .solver import solve
                job['result']=solve(payload,cancel=job['cancel'],progress=lambda text: job.update(progress=text),time_limit=budget,resume=resume)
            except Exception as exc:
                job['dependency_error']=isinstance(exc,(ImportError,OSError))
                job['error']=str(exc)
                job['resume']=getattr(exc,'resume',None)
        job['thread']=threading.Thread(target=work,daemon=True)
        _jobs[:]=[job]
        self.job=job; self.scene=context.scene;self.payload=payload
        s.open_calibration=True
        s.status=job['progress']
        job['thread'].start()
        redraw(context)
        self.timer=context.window_manager.event_timer_add(.25,window=context.window)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def finish_ui(self,context):
        context.window_manager.event_timer_remove(self.timer)
        _jobs[:]=[job for job in _jobs if job is not self.job]
        redraw(context)
        # Refresh once more after Blender releases the modal input handler.
        def refresh():
            redraw(bpy.context)
            return None
        bpy.app.timers.register(refresh,first_interval=.01)

    def modal(self,context,event):
        try:
            s=self.scene.image_reconstruction
        except (ReferenceError,AttributeError):
            self.job['cancel'].set()
            self.finish_ui(context)
            return {'CANCELLED'}
        if event.type=='ESC':
            self.job['cancel'].set()
            s.status='Cancelling\u2026'
        if event.type=='TIMER':
            if self.job['thread'].is_alive():
                s.status='Cancelling…' if self.job['cancel'].is_set() else self.job['progress']
                redraw(context)
                return {'RUNNING_MODAL'}
            self.finish_ui(context)
            if self.job['cancel'].is_set():
                s.status='Solve cancelled; previous result preserved.'
                self.report({'INFO'},_ir_iface(s.status))
                return {'CANCELLED'}
            if self.job['error']:
                remember_search(s,self.payload,self.job.get('resume'))
                if self.job.get('resume') is not None:
                    s.status='Time limit reached. Search paused; previous result preserved.'
                    redraw(context)
                    return {'CANCELLED'}
                return notify_error(self,s,self.job['error'],solve_failure=not self.job.get('dependency_error'))
            result=self.job['result']
            if result['fingerprint']!=digest(s):
                return notify_error(self,s,_ir_iface('The input changed during solving. Solve again to use the new data.'),solve_failure=True)
            store_solved_result(s,result)
            redraw(context)
            return {'FINISHED'}
        return {'RUNNING_MODAL'}


def create_reconstruction(scene):
    from .image_canvas import require_ready,set_render
    require_ready(scene.image_reconstruction)
    s=scene.image_reconstruction
    result=current_solution(s)
    if not result:
        raise ValueError('Solve the current input first. Changed markers or lens settings make the previous result stale.')
    if not s.session_id:
        s.session_id=uuid.uuid4().hex
    old=[c for c in scene.collection.children if c.get('ir_session')==s.session_id]
    if any(c.users>1 for c in old):
        raise ValueError('The result collection is shared with another scene or parent. Make it single-user before updating it.')
    from . import fine_tuning
    previous_tuning=fine_tuning.snapshot(scene) if old else ''
    active_image=scene.camera.get('ir_image_id') if scene.camera and scene.camera.get('ir_session')==s.session_id else None
    owned_names={name for c in old for name in c.get('ir_timeline_markers',[])}
    owned_markers=[m for m in scene.timeline_markers if m.name in owned_names and (not m.camera or m.camera.get('ir_session')==s.session_id)]
    bindings=[(m,m.camera.get('ir_image_id')) for m in scene.timeline_markers if m not in owned_markers and m.camera and m.camera.get('ir_session')==s.session_id]
    collection=bpy.data.collections.new('Image Reconstruction')
    collection['ir_session']=s.session_id
    created=[]
    try:
        for iid,camera in result['cameras'].items():
            image=next(i for i in s.images if i.uid==iid)
            data=bpy.data.cameras.new('IR '+image.name)
            data.display_size=scene.image_construction_fine.camera_display_size
            data.type='PERSP'; data.sensor_fit='HORIZONTAL'; data.sensor_width=36
            data.lens=camera['focal_px']*36/camera['width']
            obj=bpy.data.objects.new('IR '+image.name,data)
            created.append(obj); collection.objects.link(obj)
            rotation=Matrix(camera['world_to_camera']).transposed()@Matrix.Diagonal(Vector((1,-1,-1)))
            obj.matrix_world=rotation.to_4x4()
            obj.location=camera['center']
            obj['ir_session']=s.session_id; obj['ir_image_id']=iid
            obj['ir_fingerprint']=result['fingerprint']
            obj['ir_width']=camera['width']; obj['ir_height']=camera['height']
            obj.hide_select=s.selection_locked
            if image.image:
                data.show_background_images=True
                background=data.background_images.new()
                background.image=image.image; background.alpha=scene.image_construction_fine.image_opacity
                background.display_depth='BACK'; background.frame_method='FIT'
        locations=[Vector(x) for x in result['points'].values()]
        radius=max(.001,max((x-locations[0]).length for x in locations)*.004)
        for pid,xyz in result['points'].items():
            point=next(p for p in s.points if p.uid==pid)
            obj=bpy.data.objects.new('IR '+point.name,None)
            created.append(obj); collection.objects.link(obj)
            obj.location=xyz
            obj.empty_display_type=scene.image_construction_fine.marker_type
            obj['ir_marker_base_size']=radius
            obj.empty_display_size=radius*scene.image_construction_fine.marker_display_size
            obj.color=(.1,.8,1,1)
            obj.show_in_front=scene.image_construction_fine.marker_xray
            obj['ir_session']=s.session_id; obj['ir_point_id']=pid
            obj.hide_select=s.selection_locked
            obj['ir_fingerprint']=result['fingerprint']
        collection['ir_solution']=s.solution
        scene.collection.children.link(collection)
    except Exception:
        for obj in created:
            bpy.data.objects.remove(obj,do_unlink=True)
        bpy.data.collections.remove(collection)
        raise
    for marker in owned_markers:
        scene.timeline_markers.remove(marker)
    # Replace only generated objects in this scene's result collection.
    # User models and generated objects linked elsewhere are retained.
    for previous in old:
        for obj in list(previous.objects):
            if obj.get('ir_session')==s.session_id:
                if len(obj.users_collection)>1:
                    previous.objects.unlink(obj)
                else:
                    data=obj.data
                    bpy.data.objects.remove(obj,do_unlink=True)
                    if isinstance(data,bpy.types.Camera) and data.users==0:
                        bpy.data.cameras.remove(data)
        if not previous.objects and not previous.children:
            bpy.data.collections.remove(previous)
        else:
            previous.name='IR Preserved Modelling'
            del previous['ir_session']
    # Assign final names after retiring old generated objects, avoiding transient collisions.
    point_names={p.uid:p.name for p in s.points}
    image_names={i.uid:i.name for i in s.images}
    for obj in created:
        if obj.get('ir_point_id'):obj.name=point_names[obj['ir_point_id']]
        elif obj.get('ir_image_id'):obj.name='IR '+image_names[obj['ir_image_id']]
    if active_image:
        scene.camera=next((o for o in created if o.get('ir_image_id')==active_image),None)
    for marker,iid in bindings:
        marker.camera=next((o for o in created if o.get('ir_image_id')==iid),None)
    # Image-list order is stable even when the solver initializes cameras in a
    # different order. Only images present in this solution receive a frame.
    cameras={o['ir_image_id']:o for o in created if o.get('ir_image_id')}
    used=[image for image in s.images if image.uid in cameras]
    names=[]
    existing_names={m.name for m in scene.timeline_markers}
    for frame,image in enumerate(used,1):
        base=f'IR {frame:02d} - {image.name}'[:50]
        name=base; suffix=1
        while name in existing_names:
            name=f'{base}.{suffix:03d}';suffix+=1
        marker=scene.timeline_markers.new(name,frame=frame)
        marker.camera=cameras[image.uid]
        names.append(marker.name);existing_names.add(marker.name)
    collection['ir_timeline_markers']=names
    scene.frame_start=1;scene.frame_end=max(1,len(used))
    if scene.use_preview_range:
        scene.frame_preview_start=1;scene.frame_preview_end=scene.frame_end
    set_render(scene)
    scene.frame_set(max(1,min(scene.frame_current,scene.frame_end)))
    collection['ir_solution_signature']=scene_solution_signature(result)
    fine_tuning.rebuilt(scene,created,previous_tuning)
    s.status=''
    return collection


def generated_objects(scene):
    session=scene.image_reconstruction.session_id
    return [o for o in scene.objects if session and o.get('ir_session')==session and (o.get('ir_image_id') or o.get('ir_point_id'))]


def editing_locked(objects):
    return any(o.hide_select or any(o.lock_location) or any(o.lock_rotation) or any(o.lock_scale) or (o.lock_rotations_4d and o.lock_rotation_w) for o in objects)


class IR_OT_toggle_editing(bpy.types.Operator):
    bl_idname='image_reconstruction.toggle_editing'
    bl_label='Toggle 3D Viewport Editing'
    bl_description='Toggle selection protection for generated cameras and markers; also removes legacy transform locks. Model objects are unaffected'
    bl_options={'REGISTER','UNDO'}

    @classmethod
    def poll(cls,context):
        return context.scene is not None and bool(generated_objects(context.scene))

    def execute(self,context):
        objects=generated_objects(context.scene)
        protect=not editing_locked(objects)
        for obj in objects:
            obj.lock_location=obj.lock_rotation=obj.lock_scale=(False,False,False)
            obj.lock_rotation_w=False;obj.lock_rotations_4d=False
            if protect:obj.select_set(False)
            obj.hide_select=protect
        state(context).selection_locked=protect
        self.report({'INFO'},_ir_iface('3D viewport editing locked.' if protect else '3D viewport editing unlocked. Create / Update restores the solved transforms.'))
        return {'FINISHED'}


class IR_OT_create(bpy.types.Operator):
    bl_idname='image_reconstruction.create'
    bl_label='Create / Update Reconstruction'
    bl_description='Create cameras, timeline markers and fixed marker empties from the current solution. Updating replaces manual object transforms'
    bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        try:
            collection=create_reconstruction(context.scene)
            from .fine_tuning import show_sidebar
            show_sidebar(context)
            self.report({'INFO'},_ir_iface(f'Created {len(collection.objects)} cameras/markers. Your model objects were preserved.'))
            return {'FINISHED'}
        except Exception as exc:
            return notify_error(self,state(context),_ir_iface(exc))


class IR_OT_camera(bpy.types.Operator):
    bl_idname='image_reconstruction.view_camera'
    bl_label='Look Through Selected Image Camera'
    bl_description='Sets the scene camera and render dimensions to this image, then enters camera view'
    bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        s=state(context); image,_,_=selected(s)
        if not image:
            return {'CANCELLED'}
        if not current_solution(s):
            return notify_error(self,s,_ir_iface('The solution is stale. Solve and update the reconstruction first.'))
        obj=next((o for o in context.scene.objects if o.type=='CAMERA' and o.get('ir_session')==s.session_id and o.get('ir_image_id')==image.uid),None)
        if obj is None:
            return notify_error(self,s,_ir_iface('Create the Blender reconstruction first.'))
        if obj.get('ir_fingerprint')!=current_solution(s)['fingerprint']:
            return notify_error(self,s,_ir_iface('Update the Blender reconstruction to apply the latest solved cameras first.'))
        from .camera_link import align_frame,remember
        align_frame(context.scene,obj)
        context.scene.camera=obj
        from .image_canvas import set_render
        set_render(context.scene)
        viewports=[a for a in context.window.screen.areas if a.type=='VIEW_3D'] if context.window else []
        if viewports:
            for area in viewports:
                from .project_views import follows_editor
                if not follows_editor(context.window.screen,area):continue
                space=area.spaces.active
                if space.use_local_camera:space.camera=obj
                space.region_3d.view_perspective='CAMERA'
                area.tag_redraw()
        elif context.area and context.workspace.get('ir_workspace') and context.window:
            name=context.workspace.get('ir_return_workspace','Layout')
            target=bpy.data.workspaces.get(name)
            def view_area(workspace):
                return next((a for screen in workspace.screens for a in screen.areas if a.type=='VIEW_3D'),None) if workspace else None
            area=view_area(target)
            if area is None:
                target=next((w for w in bpy.data.workspaces if not w.get('ir_workspace') and view_area(w)),None)
                area=view_area(target)
            if area:
                area.spaces.active.region_3d.view_perspective='CAMERA'
                context.window.workspace=target
            else:
                self.report({'WARNING'},_ir_iface('Camera selected. Open a 3D Viewport to inspect it.'))
        elif context.area:
            context.area.type='VIEW_3D'
            context.area.spaces.active.region_3d.view_perspective='CAMERA'
        remember(context.scene)
        return {'FINISHED'}


class IR_OT_export(bpy.types.Operator,ExportHelper):
    bl_idname='image_reconstruction.export'
    bl_label='Export Project And Error Report'
    filename_ext='.json'
    filter_glob: StringProperty(default='*.json',options={'HIDDEN'})
    def execute(self,context):
        s=state(context)
        try:
            document=dict(project=project(s),solution=current_solution(s))
            Path(self.filepath).write_text(json.dumps(document,indent=2,allow_nan=False),encoding='utf-8')
            return {'FINISHED'}
        except Exception as exc:
            return notify_error(self,s,_ir_iface(exc))


class IR_UL_images(bpy.types.UIList):
    def draw_item(self,context,layout,data,item,icon,active_data,active_propname,index):
        split=layout.split(factor=.5)
        from .image_actions import image_extension
        name=split.row(align=True)
        name.prop(item,'edit_name',text='',emboss=False,icon='IMAGE_DATA')
        extension=image_extension(item)
        if extension:name.label(text=_ir_iface(extension))
        layout=split.row(align=True)
        count=sum(o.image_id==item.uid for o in data.observations)
        layout.label(text=_ir_iface(f'{count} Marks'))
        from .quality import badge,diagnostics
        badge(layout,diagnostics(data)['photos'].get(item.uid,('UNKNOWN',None)) if item.enabled else ('UNKNOWN',None))
        toggle=layout.row(align=True)
        toggle.scale_x=.8;toggle.scale_y=.8
        toggle.prop(item,'enabled',text='',toggle=False)


class IR_PT_marker_columns(bpy.types.Panel):
    bl_label='Marker List Columns'
    bl_idname='IR_PT_marker_columns'
    bl_space_type='IMAGE_EDITOR'
    bl_region_type='HEADER'
    bl_options={'INSTANCED'}
    def draw(self,context):
        s=state(context)
        for key in ('lock','include','error','views'):
            self.layout.prop(s,'marker_column_'+key)


class IR_UL_points(bpy.types.UIList):
    def draw_item(self,context,layout,data,item,icon,active_data,active_propname,index):
        if data.marker_column_views or data.marker_column_error:
            split=layout.split(factor=.5)
            name=split.row(align=True)
            details=split.row(align=True)
        else:
            details=layout.row(align=True);name=details
        name.prop(item,'name',text='',emboss=False,icon='EMPTY_AXIS')
        if data.marker_column_views:
            count=sum(o.point_id==item.uid and o.enabled for o in data.observations)
            details.label(text=_ir_iface(f'({count} Views)'))
        if data.marker_column_error:
            from .quality import badge,diagnostics
            badge(details,diagnostics(data)['points'].get(item.uid,('UNKNOWN',None)))
        if data.marker_column_lock or data.marker_column_include:
            toggle=details.row(align=True)
            toggle.scale_x=.8;toggle.scale_y=.8
            if data.marker_column_lock:
                toggle.prop(item,'locked',text='',icon='LOCKED' if item.locked else 'UNLOCKED',emboss=False)
            if data.marker_column_lock and data.marker_column_include:toggle.separator(factor=.4)
            if data.marker_column_include:toggle.prop(item,'enabled',text='',toggle=False)


def wrapped(layout,text,width):
    from .i18n import wrap_text
    for line in wrap_text(text, max(20,width)):
        layout.label(text=line, translate=False)


def draw_panel(self,context):
    from .ui import draw_panel as draw
    draw(self,context)


class IR_PT_image(bpy.types.Panel):
    bl_label=''
    bl_idname='IR_PT_image'
    bl_order=0
    bl_space_type='IMAGE_EDITOR'
    bl_region_type='UI'
    bl_category='Reconstruction'
    def draw_header(self,context):
        from .projects import is_active,mode_label
        title='Image Construction'
        if is_active(context.scene):title+=f' ({_ir_iface(mode_label(context.scene))})'
        from .i18n import panel_title
        self.layout.label(text=panel_title(title, context.region.width), translate=False)
    def draw(self,context):
        from .workflow import draw_controls
        from .projects import draw_header,draw_delete,mode
        from .image_canvas import progress
        header=self.layout.column();header.enabled=progress() is None
        if not draw_header(header,context):return
        if mode(context.scene)=='PERSPECTIVE':return
        from .ui import draw_panel as draw_reconstruction
        draw_reconstruction(self,context,part='HEADER')


class IR_PT_view(bpy.types.Panel):
    bl_label='Image Construction'
    bl_idname='IR_PT_view'
    bl_order=0
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_category='Image Construction'
    def draw(self,context):
        self.layout.operator('image_reconstruction.open_workspace',icon='IMAGE_DATA')


def contrast_lines(shader,vertices,color):
    # Screen-space backing keeps the actual marker centre and colour unchanged.
    # Offset geometry avoids platform-dependent wide-line GPU behaviour.
    offsets=((-1,-1),(-1,0),(-1,1),(0,-1),(0,1),(1,-1),(1,0),(1,1))
    backing=[(x+dx,y+dy) for dx,dy in offsets for x,y in vertices]
    shader.bind();shader.uniform_float('color',(0,0,0,.9))
    batch_for_shader(shader,'LINES',{'pos':backing}).draw(shader)
    shader.bind();shader.uniform_float('color',color)
    batch_for_shader(shader,'LINES',{'pos':vertices}).draw(shader)


def draw_marker_lock(shader,x,y,color,scale=1,backing=True):
    # Small closed padlock drawn as geometry, independent of font glyph support.
    paths=[[(0,0),(8,0),(8,6),(0,6),(0,0)],
           [(2,6),(2,9),(3,10),(5,10),(6,9),(6,6)],[(4,2),(4,4)]]
    vertices=[(x+vx*scale,y+vy*scale) for path in paths for a,b in zip(path,path[1:]) for vx,vy in (a,b)]
    if backing:contrast_lines(shader,vertices,color)
    else:
        shader.bind();shader.uniform_float('color',color)
        batch_for_shader(shader,'LINES',{'pos':vertices}).draw(shader)
    return 12*scale


def contrast_label(x,y,color,text):
    blf.size(0,12)
    blf.color(0,0,0,0,.95)
    for dx,dy in ((-1,-1),(-1,0),(-1,1),(0,-1),(0,1),(1,-1),(1,0),(1,1)):
        blf.position(0,x+dx,y+dy,0);blf.draw(0,text)
    blf.position(0,x,y,0);blf.color(0,*color);blf.draw(0,text)


def draw_markers():
    context=bpy.context
    if not context.scene or not hasattr(context.scene,'image_reconstruction') or context.area.type!='IMAGE_EDITOR':
        return
    from .projects import is_active,mode
    if not is_active(context.scene) or mode(context.scene)!='RECONSTRUCTION':return
    s=state(context)
    if not s.show_overlays:
        return
    image=next((i for i in s.images if i.image==context.space_data.image),None)
    if not image:
        return
    view=context.region.view2d
    image_points={p.uid:p for p in s.points}
    _,active,_=selected(s)
    shader=gpu.shader.from_builtin('UNIFORM_COLOR')
    from .calibration_guides import retained,draw as draw_epipolar
    result=retained(s)
    predicted={(r['image_id'],r['point_id']):r for r in result['reports']} if result else {}
    from .quality import diagnostics,COLORS
    grades=diagnostics(s)['marks']
    try:
        gpu.state.blend_set('ALPHA')
        from .off_cam import draw as draw_off_cam
        draw_off_cam(context,s,image,result,shader)
        draw_epipolar(context,s,image,result,active,shader)
        for o in s.observations:
            if o.image_id!=image.uid or o.point_id not in image_points:
                continue
            p=image_points[o.point_id]
            x,y=view.view_to_region((o.x+.5)/image.width,1-(o.y+.5)/image.height,clip=False)
            grade=grades.get((image.uid,p.uid),'UNKNOWN')
            color=(1,1,1,1) if grade=='UNKNOWN' else COLORS[grade]
            if not o.enabled or not p.enabled:
                color=(1,1,1,1)
            vertices=[(x-5,y),(x+5,y),(x,y-5),(x,y+5)]
            contrast_lines(shader,vertices,color)
            if active and p.uid==active.uid:
                corners=[(x-8,y-8),(x+8,y-8),(x+8,y+8),(x-8,y+8),(x-8,y-8)]
                edges=[v for a,b in zip(corners,corners[1:]) for v in (a,b)]
                contrast_lines(shader,edges,(1,1,1,1))
            label_x=x+10
            if p.locked:label_x+=draw_marker_lock(shader,label_x,y+10,color)
            contrast_label(label_x,y+10,color,p.name)
            report=predicted.get((image.uid,p.uid))
            if report:
                px,py=report['predicted']
                a,b=view.view_to_region((px+.5)/image.width,1-(py+.5)/image.height,clip=False)
                contrast_lines(shader,[(x,y),(a,b),(a-3,b-3),(a+3,b+3),(a-3,b+3),(a+3,b-3)],color)
        if current_solution(s):
            from .orientation_preview import draw
            draw(context,s,image,result)
    finally:
        gpu.state.blend_set('NONE')


CLASSES=(IR_OT_solve_failure,IR_OT_lock_points,IR_OT_remove_all_photos,IR_OT_remove_all_points,IR_OT_scale,IR_OT_reset_orientation,IR_OT_orientation,IRObservation,IRImage,IRPoint,IRSettings,IR_OT_import,IR_OT_show_photo,IR_OT_remove_photo,IR_OT_add_point,IR_OT_remove_point,IR_OT_unmark,IR_OT_mark,IR_OT_solve,IR_OT_toggle_editing,IR_OT_create,IR_OT_camera,IR_OT_export,IR_UL_images,IR_PT_marker_columns,IR_UL_points,IR_PT_image,IR_PT_view)


@bpy.app.handlers.persistent
def migrate_results(_=None):
    _solve_resumes.clear()
    from .orientation import calibration_fingerprint,geometry_fingerprint
    for scene in bpy.data.scenes:
        s=scene.image_reconstruction
        converted=any(p.checkpoint for p in s.points)
        for point in s.points:point.checkpoint=False
        if converted:s.status='Former checkpoints are now calibration markers. Solve Reconstruction again to include them.'
        if (s.floor_defined or s.floor_method=='NONE') and s.axis_direction==s.floor_normal:
            s.axis_direction=next(axis for axis in 'XYZ' if axis!=s.floor_normal)
        if not s.solution:continue
        try:
            result=json.loads(s.solution)
            old_warnings=result.get('warnings',[])
            result['warnings']=[warning for warning in old_warnings if not warning.startswith('No independent checkpoint was evaluated.')]
            if result['warnings']!=old_warnings:s.solution=json.dumps(result,allow_nan=False)
            # Pre-Progressive results omit solve_mode. Accept only an exact
            # legacy calibration match; changed marks/lenses/scale stay stale.
            import copy
            from .solver import fingerprint
            payload=project(s,include_orientation=False)
            legacy=copy.deepcopy(payload);legacy.pop('solve_mode',None)
            if result.get('calibration_fingerprint')==calibration_fingerprint(legacy):
                result['calibration_fingerprint']=calibration_fingerprint(payload)
                if result.get('geometry_fingerprint')==geometry_fingerprint(legacy):
                    result['geometry_fingerprint']=geometry_fingerprint(payload)
                # Re-enable projected links, then check the complete old input.
                s.solution=json.dumps(result,allow_nan=False)
                current=project(s);old=copy.deepcopy(current);old.pop('solve_mode',None)
                if result.get('fingerprint')==fingerprint(old):
                    result['fingerprint']=fingerprint(current)
                s.solution=json.dumps(result,allow_nan=False)
            if 'geometry_fingerprint' not in result and result.get('calibration_fingerprint')==calibration_fingerprint(project(s)):
                result['geometry_fingerprint']=geometry_fingerprint(project(s))
                s.solution=json.dumps(result,allow_nan=False)
        except (ValueError,KeyError,TypeError):
            pass


def _restrict_to_reconstruction(cls):
    previous_poll=getattr(cls,'poll',None)
    def poll(operator_class,context):
        from .projects import mode
        from .image_canvas import pending
        managed={'image_reconstruction.add_point','image_reconstruction.mark','image_reconstruction.solve','image_reconstruction.create','image_reconstruction.view_camera','image_reconstruction.apply_scale','image_reconstruction.apply_orientation'}
        return mode(context.scene)=='RECONSTRUCTION' and (operator_class.bl_idname not in managed or not pending(state(context))) and (previous_poll(context) if previous_poll else True)
    cls.poll=classmethod(poll)

for _operator in CLASSES:
    if issubclass(_operator,bpy.types.Operator):_restrict_to_reconstruction(_operator)

def register():
    global _handler
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.image_reconstruction=PointerProperty(type=IRSettings)
    from . import workflow,quality,projects
    projects.register()
    quality.register()
    _handler=bpy.types.SpaceImageEditor.draw_handler_add(draw_markers,(),'WINDOW','POST_PIXEL')
    workflow.register()
    from . import ordering
    ordering.register()
    from . import image_actions,image_canvas
    image_canvas.register()
    image_actions.register()
    from . import relink
    relink.register()
    from . import perspective
    perspective.register()
    from . import floor_guides
    floor_guides.register()
    from . import fine_tuning
    fine_tuning.register()
    from . import move_along_view
    move_along_view.register()
    from . import camera_link
    from . import project_views
    project_views.register()
    from . import ui
    ui.register()
    camera_link.register()
    from . import phone
    phone.register()
    # Blender restricts data access while enabling an installed extension.
    if hasattr(bpy.data,'scenes'):
        migrate_results()
    else:
        bpy.app.timers.register(migrate_results,first_interval=0.0)
    bpy.app.handlers.load_post.append(migrate_results)


def unregister():
    global _handler
    _solve_resumes.clear()
    from . import ordering
    from . import image_actions
    from . import perspective
    from . import floor_guides
    from . import fine_tuning
    from . import camera_link
    from . import phone
    phone.unregister()
    camera_link.unregister()
    from . import project_views
    from . import ui
    ui.unregister()
    project_views.unregister()
    from . import move_along_view
    move_along_view.unregister()
    fine_tuning.unregister()
    floor_guides.unregister()
    perspective.unregister()
    from . import image_canvas
    image_canvas.unregister()
    from . import relink
    relink.unregister()
    image_actions.unregister()
    ordering.unregister()
    from . import workflow,quality,projects
    workflow.unregister()
    if bpy.app.timers.is_registered(migrate_results):bpy.app.timers.unregister(migrate_results)
    if migrate_results in bpy.app.handlers.load_post:bpy.app.handlers.load_post.remove(migrate_results)
    projects.unregister()
    quality.unregister()
    for job in _jobs:
        job['cancel'].set()
    if _handler is not None:
        bpy.types.SpaceImageEditor.draw_handler_remove(_handler,'WINDOW'); _handler=None
    del bpy.types.Scene.image_reconstruction
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
