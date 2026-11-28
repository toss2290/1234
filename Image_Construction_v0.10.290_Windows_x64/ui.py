"""Workflow-ordered, collapsible Image Editor interface."""
from .i18n import iface as _ir_iface, solve_progress as _ir_solve_progress
def section(layout,s,prop,title,main=False,attention=False,muted=False,enabled=True):
    if main:layout.separator(factor=1.2)
    box=layout.box()
    header=box.row()
    header.enabled=enabled
    if main:header.scale_y=1.25
    if muted:
        arrow=header.row();arrow.ui_units_x=1
        arrow.prop(s,prop,text='',icon='TRIA_DOWN' if getattr(s,prop) else 'TRIA_RIGHT',emboss=False)
        label=header.row();label.enabled=False;label.alignment='CENTER'
        label.label(text=_ir_iface(title))
    else:
        header.prop(s,prop,text=_ir_iface(title.upper() if main else title),icon='TRIA_DOWN' if getattr(s,prop) else 'TRIA_RIGHT',emboss=main,toggle=main)
    if attention:
        indicator=header.row()
        indicator.alert=attention=='ERROR'
        indicator.label(text='',icon='ERROR' if attention=='ERROR' else 'INFO')
    if not getattr(s,prop):return None
    body=box.column()
    if main:body.separator(factor=.4)
    return body


def marker_selector(layout,s,prop,**kwargs):
    row=layout.row(align=True)
    label=kwargs.get('text',s.bl_rna.properties[prop].name)
    if label:
        split=row.split(factor=.35,align=True)
        split.label(text=_ir_iface(label+':'))
        row=split.row(align=True)
    row.operator_context='INVOKE_DEFAULT'
    field=row.row(align=True)
    field.operator('image_reconstruction.select_marker_reference',text=getattr(s,prop) or _ir_iface('Select Marker'),icon='DECORATE').target=prop
    clear=row.row(align=True);clear.enabled=bool(getattr(s,prop))
    clear.operator('image_reconstruction.clear_marker_reference',text='',icon='X').target=prop
    row.operator_context='INVOKE_DEFAULT'
    row.operator('image_reconstruction.pick_marker_reference',text='',icon='EYEDROPPER').target=prop


def item_list(layout,s,kind,rows):
    from .addon import _jobs
    images=kind=='images'
    index_prop='image_index' if images else 'point_index'
    items=getattr(s,kind);index=getattr(s,index_prop)
    available=not any(j['thread'].is_alive() for j in _jobs)
    row=layout.row()
    row.template_list('IR_UL_images' if images else 'IR_UL_points','',s,kind,s,index_prop,rows=rows)
    controls=row.column(align=True)
    remove=controls.column(align=True)
    remove.enabled=available and 0<=index<len(items)
    remove.operator('image_reconstruction.remove_photo' if images else 'image_reconstruction.remove_point',text='',icon='REMOVE').uid=''
    if images:
        tools=controls.column(align=True);tools.enabled=available and 0<=index<len(items)
        tools.operator('image_reconstruction.duplicate_image',text='',icon='DUPLICATE')
        tools.operator('image_reconstruction.flip_image',text='',icon='ARROW_LEFTRIGHT')
    controls.separator()
    for step,icon in ((-1,'TRIA_UP'),(1,'TRIA_DOWN')):
        button=controls.column(align=True)
        button.enabled=available and 0<=index<len(items) and 0<=index+step<len(items)
        op=button.operator('image_reconstruction.move_selected',text='',icon=icon)
        op.kind=kind;op.step=step
    if not images:
        controls.separator()
        controls.popover(panel='IR_PT_marker_columns',text='',icon='DOWNARROW_HLT')


_orientation_notice_cache=None


def axis_ready(s):
    import json
    try:
        points=json.loads(s.solution).get('alignment_base',{}).get('points',{})
        ids=[next((p.uid for p in s.points if p.name==name and p.enabled),None) for name in (s.axis_a,s.axis_b)]
        if ids[0]==ids[1] or any(uid not in points for uid in ids):return False
        return sum((a-b)**2 for a,b in zip(points[ids[0]],points[ids[1]]))>=1e-16
    except (ValueError,TypeError,KeyError):return False


def orientation_notice(s):
    import json,copy
    from .addon import project
    from .orientation import apply
    from .solver import fingerprint
    global _orientation_notice_cache
    from .addon import orientation_complete
    if not s.solution or not orientation_complete(s):return ''
    payload=project(s);axes=payload.get('axes',{})
    if not axes.get('enabled') and not (axes.get('floor') or axes.get('a') or axes.get('b')):return ''
    key=(s.solution,fingerprint(payload))
    if _orientation_notice_cache and _orientation_notice_cache[0]==key:return _orientation_notice_cache[1]
    requested=copy.deepcopy(payload);requested['axes']['enabled']=True
    error=False
    try:
        result=json.loads(s.solution);updated=apply(result,requested)
        message='' if not s.use_axes or result['fingerprint']==updated['fingerprint'] else 'Orientation preview is waiting for valid settings.'
    except (ValueError,KeyError) as exc:
        message=str(exc);error=True
    _orientation_notice_cache=(key,message,error)
    return message


def draw_solve_controls(layout,s,busy,job,width):
    from .addon import wrapped
    controls=layout.column();controls.enabled=not busy
    controls.prop(s,'solve_preset',text='Solve Mode')
    if s.solve_preset=='CUSTOM':
        values=controls.column(align=True)
        values.prop(s,'threshold');values.prop(s,'min_angle')
    colors=controls.column(align=True)
    color_header=colors.row()
    color_header.alignment='LEFT'
    color_header.prop(s,'open_color_thresholds',text='Color Thresholds',icon='TRIA_DOWN' if s.open_color_thresholds else 'TRIA_RIGHT',emboss=False)
    if s.open_color_thresholds:
        colors.prop(s,'color_good')
        colors.prop(s,'color_poor')
    controls.operator_context='INVOKE_DEFAULT'
    controls.operator('image_reconstruction.solve',text='\u25b6 Solve Reconstruction')
    if job:
        wrapped(layout,'Cancelling…' if job['cancel'].is_set() else _ir_solve_progress(job['progress']),width-4)
        wrapped(layout,'Press Esc to cancel.',width-4)


def draw_panel(self,context,part=None):
    def section(layout,s,prop,title,main=False,**kwargs):
        if main and part is not None:return layout.column() if part==prop else None
        return globals()["section"](layout,s,prop,title,main=main,**kwargs)
    import math
    from .addon import state,selected,current_solution,wrapped,generated_objects,editing_locked,reconstruction_pending
    s=state(context); root=self.layout
    from .addon import _jobs
    job=next((j for j in _jobs if j['thread'].is_alive()),None)
    from .image_canvas import progress
    canvas_job=progress()
    if canvas_job and part in (None,"HEADER"):
        box=root.box()
        wrapped(box,canvas_job['text'],max(24,int(context.region.width/7.4))-4)
        box.progress(factor=canvas_job['fraction'],type='BAR',text='Matching Image Canvases')
        box.label(text='Esc to cancel')
    busy=job is not None or canvas_job is not None
    root=root.column();root.enabled=not busy
    width=max(24,int(context.region.width/7.4))
    image,point,observation=selected(s) if part not in ('HEADER','open_calibration') else (None,None,None)
    from .image_canvas import pending,dimensions
    needs_match=pending(s)
    if needs_match and part in (None,"HEADER"):
        notice=root.box();notice.alert=True
        wrapped(notice,"Image sizes differ. Match their canvases so all cameras share consistent framing. Originals are preserved.",width-4)
        notice.operator_context="INVOKE_DEFAULT"
        notice.operator("image_reconstruction.match_canvas",icon="IMAGE_DATA")
    elif s.images and part in (None,"HEADER"):
        w,h=dimensions(s)
        root.label(text=_ir_iface(f"Project Canvas: {w} x {h}"))
    if part=='HEADER':return
    layout=section(root,s,'open_photos','1. Images',main=True)
    if layout is not None:
        layout.operator('image_reconstruction.import_photos',text=_ir_iface(f'Import Images ({len(s.images)})'),icon='IMPORT')
        from . import phone
        phone.draw(layout,context)
        from .relink import missing
        lost=missing(s)
        if lost:
            recovery=layout.box();recovery.alert=True
            recovery.label(text=_ir_iface(f'{len(lost)} missing source image(s)'),icon='ERROR')
            recovery.operator('image_reconstruction.relink_images',icon='FILE_FOLDER')
            wrapped(recovery,'Choose the original images. Matching names and dimensions do not verify image contents.',width-6)
        if s.relink_report:
            report=layout.box()
            for message in s.relink_report.splitlines():wrapped(report,message,width-6)
        item_list(layout,s,'images',3)
        thumbnails=layout.column()
        thumbnails.enabled=bool(s.images)
        thumbnails.prop(s,'show_thumbnails')
        if s.show_thumbnails:
            thumbnails.row(align=True).prop(s,'thumbnail_orientation',expand=True)
            thumbnails.operator('image_reconstruction.thumbnail_reset',icon='LOOP_BACK')
        clear=layout.row()
        clear.operator_context='INVOKE_DEFAULT'
        clear.operator('image_reconstruction.remove_all_photos',icon='TRASH')
        if image:
            disclosure=layout.row(align=True)
            disclosure.alignment='LEFT'
            disclosure.prop(s,'open_lens',text='Advanced Lens Settings',icon='TRIA_DOWN' if s.open_lens else 'TRIA_RIGHT',emboss=False)
            lens=layout.box().column() if s.open_lens else None
            if lens is not None:
                lens.prop(image,'lens_mode')
                if image.lens_mode!='UNKNOWN':lens.prop(image,'lens')
                wrapped(lens,image.lens_source,width-4)
    downstream=root.column();downstream.enabled=not needs_match
    root=downstream
    layout=section(root,s,'open_features','2. Markers',main=True)
    if layout is not None:
        from .addon import all_markers_locked
        if all_markers_locked(s):
            notice=layout.box();notice.alert=True
            wrapped(notice,'Markers are locked. Unlock them to edit.',width-4)
        from .addon import all_markers_locked
        locked=all_markers_locked(s)
        locks=layout.row();locks.enabled=bool(s.points)
        locks.operator('image_reconstruction.lock_points',text=_ir_iface(f"{'Unlock' if locked else 'Lock'} All Markers ({len(s.points)})"),icon='LOCKED' if locked else 'UNLOCKED')
        row=layout.row(align=True)
        if observation:
            row.enabled=not point.locked
            row.prop(observation,'x');row.prop(observation,'y',text='Pixel Y')
        else:
            row.enabled=False
            row.label(text='Pixel X: \u2014')
            row.label(text='Pixel Y: \u2014')
        item_list(layout,s,'points',4)
        row=layout.row(align=True)
        row.operator('image_reconstruction.add_point',icon='ADD')
        row.prop(s,'follow_feature',text='Follow',toggle=True,icon='VIEWZOOM')
        remove=layout.row()
        remove.enabled=observation is not None and not point.locked
        remove.operator('image_reconstruction.unmark',text='Remove Mark From This Image',icon='X')
        clear=layout.row()
        clear.operator_context='INVOKE_DEFAULT'
        clear.operator('image_reconstruction.remove_all_points',icon='TRASH')
        layout.prop(s,'drag_magnifier')
        layout.prop(s,'show_overlays')
        layout.prop(s,'show_epipolar')
        from .calibration_guides import retained
        if retained(s):layout.prop(s,'show_off_cam')
    if part in ('open_photos','open_features'):
        return
    root=self.layout.column();root.enabled=not needs_match
    if part=='open_calibration':
        draw_solve_controls(root,s,busy,job,width)

    result=None
    calibration_ready=False
    notice=''
    if s.solution:
        try:
            from .orientation import geometry_fingerprint
            from .addon import project
            import json
            saved=json.loads(s.solution)
            if not isinstance(saved,dict) or not isinstance(saved.get('fingerprint'),str):
                raise ValueError('Invalid saved calibration')
            result=current_solution(s)
            calibration_ready=bool(result) or (bool(saved.get('geometry_fingerprint')) and saved['geometry_fingerprint']==geometry_fingerprint(project(s,include_orientation=False)))
            notice=orientation_notice(s)
        except (ImportError,OSError) as error:
            wrapped(root,str(error),width-4)
            return
        except (ValueError,TypeError,KeyError,AttributeError):
            wrapped(root,'Saved calibration could not be read. Solve again to rebuild it.',width-4)
            return
    layout=section(root,s,'open_calibration','3. Solve Reconstruction',main=True,enabled=not busy)
    if layout is not None:
        if part != 'open_calibration':
            draw_solve_controls(layout,s,busy,job,width)
        if s.solution and not calibration_ready:
            warning=layout.box()
            warning.alert=True
            warning.label(text='Reconstruction needs updating',icon='ERROR')
            wrapped(warning,'Scene changed. Solve again to update the reconstruction.',width-6)
        from .quality import diagnostics
        if s.solution and diagnostics(s).get('stale'):
            wrapped(layout,'Colors and pixel errors are from the last solve.',width-4)
        from .addon import continuation
        if not busy and continuation(s) is not None:
            wrapped(layout,'Search paused. Continue Trying resumes the unfinished search.',width-4)
            layout.operator('image_reconstruction.solve',text='Continue Trying (10 minutes)',icon='TIME').continue_search=True
        # Legacy action messages are superseded by the actual scene-update state.
        if not busy and not notice and not s.status.startswith('Project canvas:') and 'Create / Update Reconstruction to refresh' not in s.status:
            if 'automatic lens initialization' not in s.status:
                wrapped(layout,s.status,width-4)
        if s.solution and calibration_ready and not result and not notice:
            from .calibration_guides import retained
            previous=retained(s)
            if previous and previous.get('calibration_inputs'):
                wrapped(layout,'Existing calibration retained. Solve Reconstruction to include new markers or apply pending setup changes.',width-4)
            else:
                wrapped(layout,'Pending changes: apply Scale / Orientation for setup edits; solve again for image or marker edits.',width-4)
        elif result and reconstruction_pending(context.scene,result):
            wrapped(layout,'Changes are ready. Create / Update Reconstruction to apply them to the 3D scene.',width-4)
    root=self.layout.column();root.enabled=not busy and not needs_match
    if part=='open_calibration':
        return
    axis_missing=s.floor_method=='NONE' and not axis_ready(s)
    notice_error=bool(notice and _orientation_notice_cache[2])
    layout=section(root,s,'open_orientation','4. Scale and Orientation',main=True,attention=('ERROR' if notice_error else 'PENDING') if notice else False)
    if layout is not None:
        layout.enabled=calibration_ready
        scale=section(layout,s,'open_scale','Set Scale')
        if scale is not None:
            marker_selector(scale,s,'scale_a')
            marker_selector(scale,s,'scale_b')
            scale.prop(s,'distance')
            scale.operator('image_reconstruction.apply_scale',icon='FULLSCREEN_ENTER')
        floor=section(layout,s,'open_floor','Set Floor')
        if floor is not None:
            if s.floor_method=='GUIDES':
                from .floor_guides import draw_lock_notice
                draw_lock_notice(floor,s)
            floor.prop(s,'floor_method')
            if s.floor_method=='NONE':
                tilt=floor.row();tilt.enabled=not axis_missing
                tilt.prop(s,'floor_tilt',slider=True)
            if s.floor_method=='GUIDES':
                from .floor_guides import draw_controls
                draw_controls(floor,s)
                count=3 if s.floor_guide_image else 0
            elif s.floor_method=='NONE':
                count=0
                wrapped(floor,'Use two axis markers to orient without a floor constraint.',width-4)
            elif s.floor_method=='RECTANGLE':
                wrapped(floor,'Select four corners. Slots are ordered automatically; A stays first.',width-4)
                for prop in ('floor_a','floor_b','floor_c','floor_d'):marker_selector(floor,s,prop)
                count=3 if all(getattr(s,'floor_'+k) for k in 'abcd') else 0
            else:
                floor.label(text='Define Floor With Three Markers')
                for prop in ('floor_a','floor_b','floor_c'):marker_selector(floor,s,prop)
                count=sum(bool(getattr(s,prop)) for prop in ('floor_a','floor_b','floor_c'))
                if 0<count<3:
                    wrapped(floor,'Select all three markers, or clear all three for no floor.',width-4)
            controls=floor.column()
            controls.enabled=count==3 or s.floor_method=='NONE'
            normal=controls.split(factor=.55,align=True)
            normal.label(text='Floor Perpendicular Axis')
            buttons=normal.row(align=True)
            buttons.prop(s,'floor_normal',expand=True)
            flip=floor.row();flip.enabled=count==3 or (s.floor_method=='NONE' and not axis_missing)
            flip.prop(s,'flip_floor')
            disclosure=floor.row(align=True)
            disclosure.alignment='LEFT'
            disclosure.prop(s,'open_floor_extra',text='Extra Settings',icon='TRIA_DOWN' if s.open_floor_extra else 'TRIA_RIGHT',emboss=False)
            extra=floor.box().column() if s.open_floor_extra else None
            if extra is not None:
                height=extra.row();height.enabled=count==3 or (s.floor_method=='NONE' and not axis_missing)
                height.prop(s,'floor_height')
                extra.prop(s,'show_ground')
                if s.show_ground:
                    shape=extra.row(align=True)
                    shape.prop_enum(s,'ground_shape','SQUARE')
                    if s.floor_method=='MARKERS':shape.prop_enum(s,'ground_shape','TRIANGLE')
                    if s.floor_method=='RECTANGLE':shape.prop_enum(s,'ground_shape','RECTANGLE')
                    shape.prop_enum(s,'ground_shape','CUBE')
                    shape.prop_enum(s,'ground_shape','CYLINDER')
                    extra.prop(s,'ground_opacity')
                    if s.ground_shape=='CUBE':
                        dimensions=extra.row(align=True)
                        dimensions.prop(s,'ground_length');dimensions.prop(s,'ground_width')
                    elif s.ground_shape not in {'TRIANGLE','RECTANGLE'}:extra.prop(s,'ground_size')
                    if s.ground_shape in {'CUBE','CYLINDER'}:
                        extra.prop(s,'ground_viewer_height')
                    if s.ground_shape in {'SQUARE','CUBE','CYLINDER'}:
                        offsets=extra.row(align=True)
                        for index,axis in enumerate('XYZ'):
                            if axis!=s.floor_normal:offsets.prop(s,'ground_viewer_offset',index=index,text=_ir_iface(axis+' Offset'))
        axes=section(layout,s,'open_axes','Set Axis') if s.floor_method!='GUIDES' else None
        if axes is not None:
            if s.floor_method=='RECTANGLE':
                axes.prop(s,'rectangle_heading')
                if s.rectangle_heading=='CORNERS':
                    axes.prop(s,'rectangle_start');axes.prop(s,'rectangle_end')
                else:axes.prop(s,'rectangle_edges')
            else:
                if s.floor_method=='MARKERS':axes.prop(s,'axis_method')
                if s.floor_method=='MARKERS' and s.axis_method=='MIDPOINTS':
                    first=axes.column()
                    for prop in ('axis_line_a','axis_line_b'):marker_selector(first,s,prop)
                    connector=axes.split(factor=.35,align=True)
                    connector.label(text='')
                    line=connector.row(align=True);line.alignment='CENTER'
                    line.label(text='│')
                    second=axes.column()
                    for prop in ('axis_line_c','axis_line_d'):marker_selector(second,s,prop)
                    axes.separator(factor=.6)
                else:
                    if s.floor_defined:axes.label(text='Optional: set heading with two markers')
                    for prop in ('axis_a','axis_b'):marker_selector(axes,s,prop)
            axes.label(text='Align To')
            row=axes.row(align=True)
            for axis in 'XYZ':
                cell=row.row(align=True)
                cell.enabled=not (s.floor_defined or s.floor_method=='NONE') or axis!=s.floor_normal
                cell.prop_enum(s,'axis_direction',axis)
            options=axes.column()
            names={p.name for p in s.points}
            options.enabled=bool(s.axis_a and s.axis_b and s.axis_a in names and s.axis_b in names)
            if s.floor_method=='RECTANGLE':
                options.enabled=all(getattr(s,'floor_'+k) in names and getattr(s,'floor_'+k) for k in 'abcd') and (s.rectangle_heading=='MIDPOINTS' or s.rectangle_start!=s.rectangle_end)
            if s.floor_method=='MARKERS' and s.axis_method=='MIDPOINTS':
                from .axis_midlines import complete
                options.enabled=complete(s)
            options.prop(s,'axis_reverse')
            options.prop(s,'axis_midpoint_origin')
        from .addon import axis_midpoint_active
        midpoint_active=axis_midpoint_active(s)
        origin=section(layout,s,'open_origin','Set Origin',muted=midpoint_active)
        if origin is not None:
            origin.enabled=not midpoint_active
            origin.prop(s,'origin_count')
            for prop in ('origin','origin_2','origin_3','origin_4')[:int(s.origin_count)]:
                marker_selector(origin,s,prop)
            if s.floor_defined and s.origin_count!='0':
                offsets=origin.column()
                offsets.enabled=s.origin_count=='1' and not bool(s.origin)
                for i,axis in enumerate('XYZ'):
                    if axis!=s.floor_normal:offsets.prop(s,'origin_offset',index=i,text=_ir_iface(axis+' Offset'))
        if axis_missing:
            warning=layout.box();warning.alert=True
            wrapped(warning,'Define an axis using two markers to orient the reconstruction.',width-6)
        elif notice:
            warning=layout.box()
            warning.alert=notice_error
            warning.label(text=_ir_iface('Orientation Error' if notice_error else 'Orientation Changes Pending'),icon='ERROR' if notice_error else 'INFO')
            wrapped(warning,notice,width-6)
        layout.operator('image_reconstruction.reset_orientation',icon='LOOP_BACK')
    from .quality import inspection_result
    inspected,stale_diagnostics=inspection_result(s)
    layout=section(root,s,'open_results','5. Create / Update Reconstruction',main=True)
    if layout is not None:
        if stale_diagnostics:
            wrapped(layout,'Last solve errors retained for inspection. Solve again to update calibration.',width-4)
            if image and point:
                report=next((r for r in inspected['reports'] if r['image_id']==image.uid and r['point_id']==point.uid),None)
                if report:layout.label(text=_ir_iface(f"Selected Mark Error (last solve): {report['error_px']:.2f} px"))
        if result:
            layout.label(text=_ir_iface(f"Fit RMS: {result['rms_px']:.3f} px"))
            if image:
                rows=[r for r in result['reports'] if r['image_id']==image.uid and not r['checkpoint']]
                used=[r['error_px'] for r in rows if r['used']]
                if used:
                    layout.label(text=_ir_iface(f"This Image: {math.sqrt(sum(e*e for e in used)/len(used)):.2f} px RMS"))
                    layout.label(text=_ir_iface(f'{len(used)} Fitted; {len(rows)-len(used)} Excluded'))
            if image and image.uid in result['cameras']:
                camera=result['cameras'][image.uid]
                mm=camera['focal_px']*math.hypot(36,24)/(math.hypot(camera['width'],camera['height'])*image.lens_canvas_factor)
                layout.label(text=_ir_iface(f'Solved Lens: {mm:.2f} mm Equivalent'))
            for note in result.get('orientation_notes',[]):wrapped(layout,note,width-4)
            if image and point:
                report=next((r for r in result['reports'] if r['image_id']==image.uid and r['point_id']==point.uid),None)
                if report:
                    layout.label(text=_ir_iface(f"Selected Mark Error: {report['error_px']:.2f} px"))
                    if not report['used'] and not report['checkpoint']:layout.label(text='Excluded From Fitting',icon='ERROR')
        create=layout.column();create.enabled=bool(result)
        create.operator('image_reconstruction.create',icon='OUTLINER_COLLECTION')
        generated=generated_objects(context.scene)
        if generated:
            actions=layout.column();actions.enabled=calibration_ready
            locked=editing_locked(generated)
            actions.operator('image_reconstruction.toggle_editing',text=_ir_iface('Unlock 3D Viewport Editing' if locked else 'Lock 3D Viewport Editing'),icon='UNLOCKED' if locked else 'LOCKED')
            actions.operator('image_reconstruction.view_camera',icon='VIEW_CAMERA')
        layout.operator('image_reconstruction.export',icon='EXPORT')
    # Calibration warnings must not disappear inside a collapsed Results section.
    if part in (None,'open_results') and result and result.get('warnings'):
        box=root.box();box.label(text='SOLVE NOTES',icon='INFO')
        for warning in result['warnings']:wrapped(box,warning,width-4)


# Native top-level panels retain Blender's independent collapse and drag ordering.
import bpy

class ReconstructionPanel:
    bl_space_type='IMAGE_EDITOR'
    bl_region_type='UI'
    bl_category='Reconstruction'
    @classmethod
    def poll(cls,c):
        from .projects import is_active,mode
        return is_active(c.scene) and mode(c.scene)=='RECONSTRUCTION'
    def draw(self,c):
        draw_panel(self,c,self.part)
        if self.part=='open_results':
            from .projects import draw_delete
            from .image_canvas import progress
            footer=self.layout.column();footer.enabled=progress() is None
            draw_delete(footer)

class IR_PT_images_native(ReconstructionPanel,bpy.types.Panel):
    bl_label='Images'
    bl_idname='IR_PT_images_native'
    bl_order=10
    part='open_photos'

class IR_PT_markers_native(ReconstructionPanel,bpy.types.Panel):
    bl_label='Markers'
    bl_idname='IR_PT_markers_native'
    bl_order=20
    bl_options={'DEFAULT_CLOSED'}
    part='open_features'

class IR_PT_solve_native(ReconstructionPanel,bpy.types.Panel):
    bl_label='Solve Reconstruction'
    bl_idname='IR_PT_solve_native'
    bl_order=30
    bl_options={'DEFAULT_CLOSED'}
    part='open_calibration'

class IR_PT_orientation_native(ReconstructionPanel,bpy.types.Panel):
    bl_label='Scale and Orientation'
    bl_idname='IR_PT_orientation_native'
    bl_order=40
    bl_options={'DEFAULT_CLOSED'}
    part='open_orientation'

class IR_PT_results_native(ReconstructionPanel,bpy.types.Panel):
    bl_label='Create / Update Reconstruction'
    bl_idname='IR_PT_results_native'
    bl_order=50
    bl_options={'DEFAULT_CLOSED'}
    part='open_results'

PANELS=(IR_PT_images_native,IR_PT_markers_native,IR_PT_solve_native,IR_PT_orientation_native,IR_PT_results_native)


class PerspectivePanel:
    bl_space_type='IMAGE_EDITOR'
    bl_region_type='UI'
    bl_category='Reconstruction'
    @classmethod
    def poll(cls,c):
        from .perspective import active
        return active(c)
    def draw(self,c):
        from .perspective import draw_panel
        draw_panel(self,c,self.part)
        if self.part=='open_camera':
            from .projects import draw_delete
            draw_delete(self.layout)

class IC_PT_match_images_native(PerspectivePanel,bpy.types.Panel):
    bl_idname='IC_PT_match_images_native'
    bl_label='Images'
    bl_order=10
    part='open_image'

class IC_PT_match_guides_native(PerspectivePanel,bpy.types.Panel):
    bl_idname='IC_PT_match_guides_native'
    bl_label='Perspective Guides'
    bl_order=20
    bl_options={'DEFAULT_CLOSED'}
    part='open_guides'

class IC_PT_match_origin_native(PerspectivePanel,bpy.types.Panel):
    bl_idname='IC_PT_match_origin_native'
    bl_label='Origin and Scale'
    bl_order=30
    bl_options={'DEFAULT_CLOSED'}
    part='open_origin'

class IC_PT_match_camera_native(PerspectivePanel,bpy.types.Panel):
    bl_idname='IC_PT_match_camera_native'
    bl_label='Match Camera'
    bl_order=40
    bl_options={'DEFAULT_CLOSED'}
    part='open_camera'

PANELS+=(IC_PT_match_images_native,IC_PT_match_guides_native,IC_PT_match_origin_native,IC_PT_match_camera_native)

def register():
    for cls in PANELS:bpy.utils.register_class(cls)

def unregister():
    for cls in reversed(PANELS):bpy.utils.unregister_class(cls)
