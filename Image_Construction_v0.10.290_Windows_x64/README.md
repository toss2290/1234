# Image Construction 0.10.95

Tested on Blender 5.2 on Windows x64. The extension permits installation attempts on Blender 4.2 and later, with no upper version cutoff. This is not a claim of compatibility: bundled Python libraries and Blender API differences may prevent installation or operation on untested versions. A local add-on for fitting cameras and sparse reference points from manually matched images.

## Install

Use Edit > Preferences > Get Extensions > menu > Install from Disk and select `dist/image_reconstruction-0.10.95.zip`. The ZIP includes its numerical dependencies. Save your work and restart Blender after updating an already enabled version.

## Project Modes

New Project opens a mode selection and confirmation dialog. Both modes suggest editable names ImageRecon_01, ImageRecon_02, and so on, continuing after the highest existing numbered scene name. Choose Reconstruction (multiple images) or Perspective Match (single image), name the project, then Create Project. Cancel creates nothing. The mode is fixed after creation; create another project to use a different mode. Existing projects default to Reconstruction. Perspective Match now provides single-image camera calibration using two perpendicular vanishing directions. Use Create New Project at any time; existing projects remain active in their own scenes. The project dropdown switches to the selected project scene.

## Image Thumbnails

Show Image Thumbnails in IMAGES toggles a movable filmstrip while keeping the image list. Horizontal starts at the bottom; Vertical starts on the left. Each orientation independently remembers its position, strip length and thumbnail size in the project. Drag the Images header to move, either side edge (Horizontal) or top/bottom edge (Vertical) to show more thumbnails, and any corner to change thumbnail size. The top edge in Horizontal mode scales thumbnail height directly; either side edge in Vertical mode scales thumbnail width; the header below it still moves the strip. Hovering over an edge or corner changes the cursor; resize handles are invisible. Horizontal thumbnails share a height and vary in width; vertical thumbnails share a width and vary in height, preserving source proportions. Rounded previews carry shadowed filename overlays and a matching rounded active border. While resizing, the strip follows the mouse continuously and clips partial thumbnails at its edge. On release, strip length snaps to whole thumbnails: passing halfway into the next thumbnail includes it, and shrinking below halfway removes it. Thresholds use the actual thumbnail width or height. The strip remains inside the available editor area. Escape or right-click cancels a drag. Reset Thumbnail Layout resets only the current orientation. Layouts stay within the visible editor bounds and adapt to editor resizing. Click a thumbnail to select its image; scroll over the strip or use its end arrows to browse without changing selection. The blue border follows the active image, including list selection and keyboard cycling, and brings it into view. Follow Selected Marker uses the same selection behavior. The visibility setting is saved per project. Thumbnail clicks do not place markers; the strip hides when the project is closed or the editor is too small.

## Workflow

Open N > Reconstruction in any Image Editor, or use the Image Reconstruction workspace button in a 3D Viewport. Create New Project is always available above both tools. Its confirmation explains that the current project is kept in its scene and the new project opens in a separate scene. The header dropdown switches the entire scene; there is no close X. Edit its name below the header. Delete Project at the bottom is the separate permanent removal action.

1. **Images:** import upright perspective images of the same rigid subject. Advanced Lens Settings is optional; Automatic estimates the lens without a supplied value. Approximate refines a starting estimate; Known / fixed retains a trusted 35mm-equivalent value.
2. **Markers:** add/select a named feature and click its physical location in each image where it is visible. Drag for precision; right-click an existing mark to select it. Arrow keys cycle images. One undo reverses a drag. Place at least 12 well-spread shared fitting features across a starting pair, including different depths; later images need at least 8 usable observations and sufficient overlap. Optional independent checkpoints are withheld from camera fitting and need at least three views for a held-out-view check.
3. **Solve Reconstruction:** choose Default or Custom. Default uses 3 px fit tolerance and a 1 degree minimum view angle. Custom exposes both values. Returning to Default restores those numbers. Older custom values remain Custom when opening a saved project. Click Solve Reconstruction, review the short image-check dialog and click Solve. Escape cancels numerical work.
4. **Scale and Orientation — Scale:** after solving, optionally select two reconstructed features, enter their real distance in scene units and click Apply Scale. This resizes camera positions and points together without recalibration or changing their image projections. Repeated application starts from a saved reference to avoid accumulated drift. Scale sets size; it does not validate shape.
   **Orientation:** optionally define a floor with three non-collinear features, select a normal axis, and use two features to define a different axis along the floor. Select a single origin or average of two to four features; assigned origins project onto the floor. A blank origin uses the floor centre and can move along the floor. Without a floor it uses the axis midpoint. Click Apply Orientation to activate. Floor/axis flips and floor/origin offsets then update the image preview immediately. Reset Orientation returns to the stored calibration basis, preserves scale and keeps your reference selections. Older results whose original orientation was already baked use their saved basis.
5. **Create / Update Reconstruction:** inspect fit errors, exclusions and any checkpoint errors, then Create / Update Reconstruction to refresh the actual Blender cameras and plain-axis empties. Each solved image gets a timeline camera marker. Updates overwrite manual transforms of generated objects but preserve user model objects. Use Unlock Editing to make generated objects selectable.

All group headings are uppercase and sections collapse. MARKERS contains Follow Selected Marker, the drag magnifier and Show markers. SCALE AND ORIENTATION combines scale, floor, axis and origin. Ground shape/opacity/size controls are inside FLOOR. Existing marker names are preserved; newly added markers use Marker 01, Marker 02, and so on. Hover over controls for explanations. Opening a section never changes calibration. Important calibration notes and pending-change status remain visible.

Quality colours follow the active tolerance: green up to the tolerance, yellow up to twice it, red above it or for excluded fitting observations, and grey when not evaluated. Row ratings also account for excluded observations. These measure image agreement, not certainty about 3D shape.

Changes to images, matching marks, lenses or calibration settings require another solve. Scale and orientation have their own Apply buttons. Create / Update is still needed to refresh generated 3D objects after preview changes. Save the `.blend` to preserve projects; keep source images accessible. Export Project and Error Report writes diagnostic JSON; JSON import is not implemented.

## Included example

`examples/Start_Here_Demo.blend` contains four synthetic images and 36 features. Solve and Create / Update to inspect it. Its known-geometry tests check implementation behaviour; they do not establish accuracy on arbitrary real-world images.

Each marker row has a toggle immediately before its red X. It enables or disables the whole marker across all images, preserving every placement for re-enabling. The toggle is available even when the marker has no mark in the current image. Changing it requires another solve. Image inclusion toggles sit beside their red X buttons too. The red X on a marker row deletes the marker across all images; Remove Mark from This Image removes only its mark in the current image.

The interface uses Marker for a tracked physical point, Mark for its placement in one image, and Floor for the reference plane. Calibration remains the technical term for calculating camera parameters; Solve Reconstruction is the action that calculates cameras and 3D markers. Existing marker names and project data are preserved.

## Earlier releases and technical background

The following records describe earlier versions. For the current controls and workflow, follow the instructions above.

## Calibration reliability

### Version 0.3 changes

Calibration creates one fixed global empty per reconstructed feature. Camera changes never move, hide, duplicate, or mirror those empties. Generated transforms are unrestricted; selection is protected using the Outliner selection flag. Use Unlock Editing / Lock Selection in the Reconstruction sidebar to toggle it for all generated cameras and markers. This also removes transform locks from older scenes. Manual edits are replaced by Create / Update; model objects are unaffected. Recalibration changes the global solution; Create / Update applies it and preserves existing timeline camera bindings.

Automatic initialization now tries overlapping subsets, adds cameras using shared reconstructed landmarks, and jointly refines cameras, free focal lengths and 3D points. A starting pair still needs 12 shared fitting observations. Later images need at least 8 marked fitting observations with sufficient overlap and depth; every feature does not need to appear in every image. Additional robust starting estimates are tried when the full image set lacks direct lens-calibration overlap. Initialization may take several minutes on difficult sets and can be cancelled. Failed calibration preserves the previous output.

The selected image now shows its own fitting error and excluded observations. Raising tolerance permits approximate fits; it never gives each camera a different version of the object. Mark only identifiable physical features, not guessed hidden corners, reflections, or shadows. Missing or rejected features are reported rather than fabricated.

`examples/Mercedes_AMG_One/Mercedes_AMG_One_Static_Calibration.blend` replaces the earlier guided demonstration. Seven independent images calibrate through the public automatic solver with no supplied lenses or camera positions. It has 35 fixed empties and seven timeline camera cuts, packed images, 3.504 px fitting RMS and 16.284 px held-out checkpoint RMS at 2560 x 1440. It is not pixel-perfect; manual observations still need improvement. Five flipped copies in the source set are omitted because they supply no independent opposite-side views. Scale is arbitrary.

More images do not automatically resolve an ambiguous arrangement. Flat subjects, nearly parallel viewing directions and some arrangements where cameras aim at one common point cannot reliably determine independent unknown lenses. The add-on checks the initial calibration for weak constraints and rejects estimates at its search bounds. Add images from different positions and viewing directions, mark features at different depths, or fix one trustworthy lens when it reports ambiguity. These checks are not a calibrated confidence score and cannot detect every incorrect reconstruction.

Automatic focal search covers 0.15–8 times the longest image dimension, approximately 5–277mm equivalent for a 4:3 image. Very wide or long lenses may fall outside this range. Lens grouping is not implemented; each free image has its own focal length. Approximate values supply an extra starting estimate, not a constraint or guarantee that the output stays close to them.

When updating a 0.1 project, choose Known / fixed for each image if you want to retain the previous fixed-lens behaviour, then solve again. Otherwise, previously saved images use the new Automatic default. Old results become stale until re-solved.

## Current boundaries

No automatic feature matching, mesh generation, texture projection, lens-distortion calibration, planar-only solving or measurement certification. Unsupported/unstable projects are rejected when detected, but not every incorrect input can be diagnosed automatically. Reflective, transparent, moving and featureless subjects are difficult. Real-image field validation is still needed before relying on this for client measurements.

The solver estimates independent focal lengths from fundamental matrices using multiple starting estimates and essential-matrix constraints, then refines free lenses with the cameras and points. Known lens values remain fixed. The solver uses essential-matrix initialization, triangulation, incremental camera positioning and robust bundle adjustment. It reports outliers and held-out checkpoint errors. Computation stays on your computer. File access is limited to importing images, saving Blender projects and explicitly exporting reports.

## Development

`tools/prepare.py` extracts the exact wheels in `vendor` for source tests. Run `tests/test_solver.py` and `tests/blender_integration.py` with Blender's `--background --factory-startup --python-exit-code 1 --python` options. Integration tests create the synthetic example. `tools/build.py` creates the installable ZIP. The add-on is GPL-3.0-or-later; third-party wheels include their own licenses. See VALIDATION.md for tested scope.

## Follow and drag (0.4.1)

Follow Selected Feature keeps the selected observation centred while cycling images or selecting another feature, maintaining the current zoom. The setting also works when choosing images manually. An image without that observation is left uncentred and the sidebar indicates that it has not been marked there. Follow changes only the editor view; it does not alter observations, cameras or calibration.

In Start Work, press and drag anywhere inside the image to place/move the selected feature. The marker previews continuously and commits on release, with one undo step per gesture. Escape or right-click cancels an unfinished drag; Escape when not dragging stops Start Work. Each image row displays its total placed-marker count, including observations disabled for fitting. Repositioning a marker does not increase this count.


## Precision placement (0.4.3)

Follow Selected Feature now computes and applies the new image's complete view transform synchronously, before redraw. This removes the delayed centring timer and preserves zoom after panning or changing features. Images still need their normal disk/GPU loading time on first display.

Magnifier While Dragging is enabled by default. In Start Work, hold the left mouse button to see a 160-pixel square beside the pointer with a crosshair centred on the marker. It magnifies the view four times, with a minimum of four screen pixels per source pixel. The square moves to the other side near the canvas edge; areas beyond the source image remain dark. Release to commit, or press Escape/right-click to cancel. Toggle the magnifier off in the sidebar if desired.

## Timeline cameras (0.4.3)

Create / Update Reconstruction binds one camera marker per solved image, starting at frame 1 in image-list order. The scene start/end (and enabled preview range) become 1 through the number of reconstructed images. The current frame is clamped to that range and its camera becomes active. Step frames in the Timeline to inspect successive cameras in camera view. Updates replace this reconstruction's generated markers without duplicates; separately authored markers are preserved, including camera cuts rebound to replacement cameras. Existing user camera cuts on the same frames can conflict with generated cuts and should be moved if they override the desired camera.

## Axis line and floor (0.5.0)

After solving, enable Set origin, axis and floor. Select Axis start and Axis end and choose X, Y or Z. Start to end defines the positive direction; Reverse axis direction swaps it. Choose an optional Origin feature, or leave it blank to use the reconstructed midpoint of the axis line. This midpoint is in 3D, so its projection need not be the exact midpoint of the two image observations.

Enable Define floor with three features and select three distinct, non-collinear reconstructed points. Their A-B-C order defines the up direction; Flip floor up direction reverses it. X/Y lines are projected into this plane, making the floor horizontal even with imperfect input. Z lines must point along the floor normal within 10 degrees; conflicting directions are rejected. With Z selected, floor A to B determines the remaining heading. With no floor, a line fixes only one axis; the remaining rotation uses a deterministic reference and has no measured physical meaning.

Apply Orientation updates the solved result and its image preview without recalibrating. Then Create / Update Reconstruction refreshes the 3D cameras and features. Coloured X/Y/Z lines appear at the chosen origin or axis midpoint; the floor triangle is shown as a translucent overlay. Show feature markers controls these overlays as well. The triangle is an orientation reference, not a generated mesh. Choose an origin on the floor if the floor must be at Z = 0; an origin above the floor intentionally leaves the floor at a negative Z height.

Changing marks, images, lens settings or scale requires a new solve. Projects solved before 0.5.0 need one new solve before Apply Orientation can be used. Legacy three-feature orientation remains supported until the new axis endpoints are entered. Orientation changes preserve the complete camera/point geometry and reprojections; repeated application starts from the saved calibration basis to avoid cumulative drift.

## Averaged origin (0.5.1)

Origin markers offers Single / axis midpoint, Average of 2, Average of 3, and Average of 4. Select distinct reconstructed features in every displayed field for an average. Their equal-weight 3D centroid becomes the origin and the axis-preview location. This does not change scale, axis direction or the floor definition. Use Apply Orientation, then Create / Update Reconstruction. Existing single-feature and blank-origin midpoint settings are retained. Three origin markers need not form a triangle, and four need not be coplanar; the non-collinearity requirement belongs to floor selection only.

## Ground plane and constrained origin (0.6.0 — replaces earlier floor behaviour)

Select three floor features, choose Floor normal axis (X/Y/Z), and define a second axis with two features. The normal-axis button is disabled in the second-axis row; changing the normal automatically selects another second axis if necessary. The second-axis line is projected onto the floor, and the third axis completes a right-handed coordinate system. Flip floor up direction reverses the normal. A perpendicular second-axis line is rejected.

Apply Orientation shows a translucent gridded ground plane in each reconstructed image, clipped to the image boundaries and camera horizon. Show ground plane and Ground opacity control its visibility. This is a finite visual reference extending around the reconstructed subject, not a mesh or surface detector. It cannot occlude itself behind objects in the images.

Floor height offset moves the reference plane along its positive normal, measured in reconstruction/scene units from the three floor markers. After applying a valid orientation, dragging or typing this value updates the preview immediately without recalibration. Create / Update Reconstruction commits the current result to the 3D cameras and features.

Assigned origins (one feature or an average of 2–4) project onto the shifted floor along the normal. With no origin assigned, the origin starts at the three floor features' centroid on the shifted plane. Two draggable Origin offset fields allow movement along the plane's remaining axes only. For Z normal these are X/Y; for X normal Y/Z; for Y normal X/Z. These offsets are disabled for assigned origins. The floor always passes through the origin, so its normal-axis coordinate is zero. Offsetting floor height moves the floor relative to the reconstructed subject, while the complete camera/point geometry and projections stay unchanged.

Without a floor, the existing single/averaged origin and axis-midpoint fallback continue to apply. For an existing 0.5.x calibration, select valid distinct normal/second axes and click Apply Orientation to use the new floor behaviour.

## Compact ground preview (0.6.1)

The ground overlay is now a small square with a centre cross, centred on the three floor references projected onto the shifted plane. Its default side length is half the longest distance between those three floor features; other reconstructed points no longer affect its size. Ground preview size scales it visually without changing the calibration, floor position or origin. Existing saved ground previews use the smaller square immediately. A square on a 3D plane naturally appears foreshortened in an image.

Reassigning already reconstructed markers to the floor, axis or origin needs Apply Orientation, then Create / Update Reconstruction for the 3D objects. Editing image observations, lens settings or other calibration inputs requires solving again.

## Ground overlay shape (0.6.2)

Choose Square or Triangle under Ground overlay shape. Square keeps the adjustable preview size. Triangle uses the three selected reconstructed floor features exactly when Floor height offset is zero, and translates that same triangle along the normal when the height offset changes. Triangle has no size control or internal cross. Both shapes share opacity and visibility controls. Switching shape is immediate and does not need Apply Orientation or a new solve.
0.6.2 also corrects the vertical projection of floor polygons, so both shapes align with the reconstructed features rather than appearing vertically mirrored.

## Direct selection and fit quality (0.7.0)

Images display when selected in the Image Editor; Open Image was removed from the panel. Each image and feature row has its own minus button, targeting that row by persistent ID. Removing an image removes its project observations, not its source file. Removing a feature removes all its image marks. Existing undo support remains; selecting another row is not required before removal.

Right-click within 14 screen pixels of a visible mark selects the nearest feature without moving it. This works with Start Work on or off. Empty space retains normal right-click behaviour. During a placement drag, right-click cancels the drag instead. Hidden marker overlays cannot be picked. Follow Selected Feature still centres a newly selected feature when enabled.

Image and feature lists show coloured fit-quality indicators and RMS pixel values. Marks in each image use their individual report colour, with a white outline around the selected feature. Green means error at or below the fit tolerance; yellow is above tolerance up to twice tolerance; red is above twice tolerance. At the default 3px tolerance, this is <=3px, >3–6px and >6px. Rejected ordinary observations are red regardless of error. Grey means disabled, unevaluated, unsolved or stale.

A row aggregates all its reported errors, including outliers and available checkpoint test errors. Any rejected ordinary observation makes a row at least yellow; 25% or more rejected makes it red. Thus its RMS may differ from the fitted-only image summary. Missing reports do not count as zero error. Checkpoint test reports are evaluated by their error rather than being labelled rejected just because they were withheld from fitting. Checkpoint observations used only to triangulate the test point have no independent error report and remain grey.

These colours measure image agreement, not calibration contribution, depth reliability or measurement accuracy. Small residuals do not guarantee a strong reconstruction. Changing calibration inputs clears stale colours until solving again; valid saved solutions show diagnostics immediately. Reassigning orientation references temporarily clears stale colours until Apply Orientation. Quality indicators do not automatically disable or remove anything.

## Project spaces and automatic work (0.8.0 — replaces Start/Stop Work)

Open Reconstruction in the Image Editor sidebar in any workspace. With no active project, only the project selector and New Project controls are shown. New Project asks for a name and creates an empty Blender scene with independent images, features, settings, calibration, generated objects and timeline. Projects share the Image Construction workspace rather than duplicating editor layouts. The Project name field renames the project scene.

Use the dropdown left of New Project to switch projects. The top X closes the current project without deleting it; the panel collapses to the selector/new-project controls and its displayed image is cleared. Choose the project again to reopen its data and selected image. Closed projects are retained in the .blend. Existing reconstruction scenes are automatically discoverable under their scene names; they do not require reimporting or recalibration.

In an active project, click/drag to place the selected feature, right-click a mark to select it, and use arrows to cycle images. No Start/Stop mode is needed. Escape or right-click cancels a current drag; Escape does not close the project. Each completed drag is one undo step. Automatic placement operates in Image Editor View mode on the selected project image. Closing the project disables the marking/navigation operators. The ordinary Blender Sample tool handles clicks when the reconstruction placement operator does not apply.

A red Delete Project button appears only at the bottom of the active project's panel and asks for confirmation. It removes that project scene and its reconstruction settings, not other scenes or original image files. Shared object/image datablocks are not purged. Deletion is blocked while a solver is running. Use the top X when you merely want to put a project aside. Save the .blend to preserve all project scenes and their current settings.

## Compact project header (0.8.1)

The left arrow lists created reconstruction projects only, with no No active project entry. It is disabled when there are no projects. The centre displays the active project name, or a + New Project button when no project is active. The right X closes the project without deleting it and restores the New Project button. The editable Project name field appears directly below for an active project. To create another project, close the current project with X, then choose New Project; the previous project remains in the arrow menu. Permanent deletion remains at the bottom of the panel.
0.8.2: Reconstructed feature empties now use Plain Axes instead of spheres. Create / Update Reconstruction applies the display change to an existing project; no new solve is required.


## Layout update 0.9.51

Marker name and pixel coordinates sit above the marker list. Add Marker and Follow share a row below the list, followed by Remove Mark from This Image. Main sections have additional spacing and larger, theme-coloured collapsible headers; nested headings remain compact.


Remove Mark from This Image removes only the selected marker's mark in the current image. The marker itself and its marks in other images are kept. This explanation is also available by hovering over the button.


Marker crosses, labels, selection borders and reprojection error lines have a dark screen-space outline to improve visibility against similarly coloured images. Quality colours and marker positions are unchanged.


Uncalibrated, unevaluated and disabled image markers and their labels display white with dark outlines. Evaluated markers retain green/yellow/red fit colours. Unevaluated list badges remain grey.


The scene-update reminder compares the solved reconstruction with the version last applied to the 3D scene. It clears after successful Create / Update and returns when new reconstruction changes need applying. Display-only changes do not trigger it. The applied state is saved in the blend file.


List toggles use standard Blender checkboxes: checked means enabled and unchecked means disabled. The borderless X removes the item.


Delete All Markers sits below Remove Mark from This Image and clears all markers, their marks, and marker-based scale/orientation references. Remove All Images sits before Advanced Lens Settings and clears images and their marks while retaining marker definitions. Both buttons ask for confirmation, support Undo, and preserve source files, other projects and existing 3D objects. They are disabled when their lists are empty or a solve is running.


Fit tolerance and minimum view angle remain visible in both settings modes. Default shows the recommended values disabled; Custom enables editing without changing the panel height.


Define floor with three markers is a label, not a checkbox. Floor A/B/C are always visible: leave all three blank for no floor, or select three distinct reconstructed markers and Apply Orientation. An incomplete selection prompts you to complete or clear it. Clearing all three and applying orientation removes the floor without recalibrating.


Interface labels and buttons capitalize each word. Tooltips, confirmation messages and sidebar messages use normal sentence case. Section headings retain their uppercase styling. Acronyms, standard unit symbols and saved project/image/marker names keep their existing spelling.

## Deleting And Ordering (0.9.51)

Remove All Images and each image's X remove only project entries and their marks. Image datablocks, including packed data, remain in the blend file with a fake user so they survive saving and reopening. Source files on disk remain. Delete All Markers deletes the marker definitions and their marks.

To reorder either sidebar list, select an item and use the up/down arrows beside the list. The minus button removes only the selected item. List grips and per-item X buttons have been removed. Arrows are disabled at the list boundaries; controls are disabled for empty lists and while solving. Thumbnails support direct press-and-drag in both orientations. Both image controls share one saved order. Selected items, marker links and valid calibration survive reordering. Use Create / Update Reconstruction afterwards to refresh generated camera timeline order.



## Duplicate Project (0.9.51)

Duplicate Project sits above Delete Project. Its confirmation dialog suggests the next available numbered name based on the current project name (ImageRecon_01 becomes ImageRecon_02), and lets you edit it. Duplicate Project creates and activates a full scene copy with independent marker placements, settings, objects and camera bindings, preserving the current calibration and locked mode. The original remains selectable. Empty or already-used names are rejected. Duplication is disabled while a solve is running.





Thumbnail reordering now displays a translucent, rounded image ghost with a blue outline and subtle shadow, following the cursor at the original grab offset. Snapping remains unchanged. The ghost disappears on release or cancellation and is not saved in the project.




The add-on display name and dedicated workspace are Image Construction. The Image Editor panel title includes the active mode: Image Construction (Reconstruction) or Image Construction (Perspective Match). With no active project it shows Image Construction. The separate mode/padlock row is removed; Project Name remains editable. The internal extension ID is retained for existing projects and upgrades.



Thumbnail visibility, orientation and layout reset controls are disabled while the project image list is empty. Their saved values remain unchanged and controls enable when an image is added.



## Image Editing And Inline Names (0.9.51)

Double-click an image or marker name in its list to edit it using Blender's native inline text field (Ctrl-click also activates it). Enter confirms and Escape cancels. Image names are project display names; source filenames stay unchanged. Names are made unique within each list. Marker scale/origin/floor/axis references follow renaming, and a valid calibration stays valid.

The image list side controls include Duplicate Selected Image and Flip Selected Image Horizontally. Duplicate copies the entry, lens settings and all marks, inserts it immediately after the source, and selects it. It shares the source image data until flipped; source files are never duplicated on disk. A duplicate is not an additional viewpoint for calibration.

Flip Horizontal creates a packed image copy, mirrors every mark on that image with x = width - 1 - x, and leaves other entries and the source unchanged. Thumbnails, the Image Editor and future camera backgrounds use the mirrored copy. Solve again after changing the image set or flipping an image. Vertical flipping is not included.



Image inline renaming edits the base name only; the source extension is displayed separately and preserved. Duplicate-name numbering appears before the extension. The separate Marker Name field is removed; rename markers directly in the list.



The Image Construction workspace is placed last when first created. Reopening an existing workspace preserves its position, including any manual rearrangement.



New Image Construction workspaces open with the Reconstruction sidebar tab selected automatically, showing the add-on immediately. Category selection occurs after the Image Editor sidebar initializes.



## Perspective Match (0.10.0)

Create a new project and choose Perspective Match. This mode is separate from Reconstruction. The first implementation supports two vanishing directions, with automatic or known focal length. It does not reconstruct a mesh, perform automatic line detection, import fSpy files, correct lens distortion, or provide fSpy's one-point/three-point calibration variants.

1. Import one upright image. Each guide pair must follow two different edges that are parallel in the real scene. Directions A and B must be perpendicular to each other in 3D, even though they are not perpendicular in the image.
2. Choose the world axis for each pair, then drag A1-A4 and B1-B4 onto those edges. Reverse A/B changes positive axis direction. Drag Target lets you isolate guide, origin, distance or principal-point handles when they overlap. Escape/right-click cancels a drag.
3. Drag O to the desired world origin. Without a known measurement, Camera Depth determines an arbitrary scene scale. With Known Distance enabled, set an axis and distance, then place D at that distance from O along the positive axis. O-to-D must align with the chosen axis direction. Scene unit settings apply to distance controls.
4. Automatic lens assumes the chosen principal point and square pixels. Image Center is suitable for an uncropped image; Manual exposes P for a known off-center optical center. Known Lens uses a 36 mm horizontal sensor equivalent, which can differ from the physical lens of a smaller camera sensor.
5. Perspective matching is always live from image import onward. Dragging updates the numerical result, faint converging guide extensions and the origin's XYZ preview. Invalid configurations show an explanation and cannot be applied. Guides alone do not establish measurement accuracy.
6. Create / Update Camera applies the result, image background, image-sized render resolution and square pixels to this project scene. Look Through Camera opens a 3D viewport while preserving the matching workspace. The image background is a viewport reference, not a rendered backdrop. Use Create / Update Camera after further matching changes.

The centered-principal-point assumption can be wrong for cropped images. Strong barrel/pincushion distortion and non-perpendicular reference directions also prevent an accurate match. Nearly parallel projected guide lines may not determine an automatic lens; a known lens or a more useful image is then needed.

`examples/Perspective_Match_Demo.blend` contains a packed synthetic image, a matched camera, prepared guides and a 2 x 3 x 2 reference box. It opens directly in Image Construction with the add-on panel selected. It is a geometry verification example, not a claim that real photos match to synthetic precision.

### Live Perspective Preview (0.10.1)

Live Match starts automatically on image import and updates while guides are dragged. Valid matches show faint axis-colored guide extensions converging at the vanishing points. Invalid configurations hide these extensions and the axis preview. Create / Update Camera applies the preview to the scene.

### Always-Live Matching And Image Opacity (0.10.2)

Removed the Live Match checkbox and manual Match Perspective button. Matching is always live, including projects previously saved with it disabled. Image Opacity in the Image section fades the displayed image into the editor background while retaining visible guides. It defaults to 1 (fully visible), is saved per project, and does not alter source pixels or camera calibration. Create / Update Camera remains the explicit scene update.

### Installation Fix (0.10.3)

Defer existing-project refresh until registration finishes, avoiding scene access while Blender restricts its data API during extension enable/update. Pending refresh is cancelled on disable.

0.10.4: Image Opacity now has a minimum of 0.01 and a maximum of 1.

### Signed Axes And 3D Guides (0.10.5)

Direction A/B now offer +X, -X, +Y, -Y, +Z, -Z in one dropdown each. Existing saved axis and reverse settings are preserved. Under Perspective Guides, choose Off, Box, XY Grid, XZ Grid or YZ Grid. Guide Size controls visual extent relative to camera distance. Guides update live, appear only for valid matches and create no scene geometry.

### Reconstruction Floor Direction Guides (0.10.6)

After calibration, open Scale And Orientation > Floor and choose Direction Guides. Select a calibrated image and click Use Selected Image. Two orange segments (A1-A2, A3-A4) must follow edges parallel in the subject; two purple segments (B1-B2, B3-B4) follow another floor-parallel direction. The directions must differ, but need not be perpendicular. The edges can sit at different heights above the intended floor.

With Edit Floor Guides enabled, drag their endpoints. Drop within 12 UI-scaled pixels of a mark to link it; linked endpoints have a double ring. Drag away to detach, or hold Alt / turn off Snap To Markers for free placement. Endpoint selects a handle for Link Selected Marker or Detach. Links use stable marker IDs and follow the mark in the reference image. Missing links are flagged and cannot be applied. Escape restores both positions and links. Turn Edit Floor Guides off to return to normal marker placement.

An optional Floor Height Marker establishes a point on the plane; otherwise the reconstructed marker centre supplies the initial height. Floor Height Offset shifts the plane along the chosen normal. Apply Orientation updates the floor without solving the reconstruction again; Create / Update Reconstruction applies the orientation to scene objects. Blank Axis Start/End fields use Direction A for the second axis; existing marker-based axis controls can override it. Flip Floor Up Direction reverses the normal. The guide method uses the square overlay, since it has no defining three-marker triangle.

This method uses one reference camera's existing calibration. It does not repair distorted images, inaccurate guides or an incorrect calibration. Editing actual calibration marks still requires solving again. Changing the reference image resets guides; Reset Guides On Selected Image also clears links. Flipping the reference image mirrors free guide positions along with its marks.

### Faint Projected Floor References (0.10.7)

When Direction Guides is selected, the reference image shows faint hollow markers for reconstructed points without a placed mark in that image. These are X-ray predictions and may lie behind the subject. They appear only on the selected floor reference image, only with a current calibration, and only within the image in front of the camera. No visibility/occlusion assumption is made. Placed marks keep priority.

Drag guide endpoints onto a projected marker to link, or right-click it to select it and use Link Selected Marker. The endpoint status identifies projected links. Projections use the immutable calibration reference, so applying orientation cannot move the guide targets or cause feedback. No observation is created. Changing calibration inputs hides predictions until solving again.

0.10.8: Floor guides now show only the clicked endpoint and its link status, without the endpoint dropdown or manual link/detach buttons. Drag to snap or detach. Changing or clearing Floor Height Marker automatically refreshes an applied orientation, retaining calibration diagnostics and projected references.

0.10.9: Added Floor Perpendicular Axis label above the floor X/Y/Z choices.

0.10.10: Floor direction-guide lines, endpoints and labels use axis colors: X red, Y green, Z blue. Direction A uses Second Axis; Direction B uses the other axis perpendicular to the Floor Perpendicular Axis. Colors update as these selections change. Missing-link errors retain red. This display convention does not impose perpendicularity on the guide directions.

0.10.11: Second Axis and its marker references now refresh applied orientation automatically. Guide colors derive from the actual oriented world directions, including marker-axis overrides, rather than assuming A/B ordering. Guides within 10 degrees of a floor-plane world axis use that axis color; oblique or unapplied guides use neutral grey instead of suggesting a false axis alignment. Calibration mark diagnostic colors remain independent.

0.10.12: Direction Guides now define the entire orientation without a separate Axis section or marker-axis override. Floor Perpendicular Axis chooses the plane normal; the displayed A/B assignments can be swapped. Reverse Guide A/B change directions while preserving a right-handed frame; reversing one also reverses the normal. The Three Markers method retains its Axis section. Existing guide projects can click Apply Orientation once to adopt the new mapping, then Create / Update Reconstruction; no recalibration is required.

0.10.13: Floor method renamed Direction Axes. Full-width Edit Floor Axes toggle highlights when enabled. Labels use Axis A, Axis B, Swap Axes and Reverse Axis A/B. Removed endpoint selector/status UI; direct dragging, snapping and linked endpoint rings remain. Saved property identifiers and calibration behavior are unchanged.

0.10.14: Removed the lingering Endpoint dropdown drawing call.

0.10.15: New/reset Direction Axes have eight separated endpoints. Existing placements remain unchanged. Faint viewport-clipped extensions follow the axis lines toward their vanishing points, updating during dragging when the reference calibration and directions are valid.

0.10.16: Switching floor methods automatically refreshes previously applied orientation when the selected method has valid inputs. Calibration diagnostics no longer depend on orientation settings, so pending or incomplete orientation cannot grey out valid fit colors. Actual calibration-input edits still invalidate diagnostics.

0.10.17: Orientation Needs Attention appears with a specific explanation immediately above Apply Orientation / Reset Orientation. A light-blue indicator beside the Scale And Orientation header remains visible when collapsed. The notice clears when orientation is valid and applied. Marker diagnostic colors are unchanged.


## 0.10.18
Orientation errors now appear in a boxed native Blender alert with red text and an error icon above Apply Orientation and Reset Orientation. The section header also shows an error icon. Valid pending changes remain neutral. Marker calibration colors are unchanged.


## 0.10.19
Switching projects restores the destination project's image even if the Image Editor retains an image from the previous scene. Empty projects clear the editor. Deferred updates are ignored if another project has since been selected.


## 0.10.20
Markers have individual placement locks and a Lock All Markers / Unlock All Markers toggle before Delete All Markers. Locks prevent placement, dragging, numerical coordinate edits and Remove Mark From This Image. Intentional deletion of marker definitions remains available. Direction Axes become draggable when all markers are locked, replacing Edit Floor Axes. A red warning explains the requirement when any marker is unlocked. Solving, diagnostic colors and snapping to locked markers remain available.


## 0.10.21
Locked markers display a small padlock before their name on the image. Calibration colors remain unchanged. Projected floor-reference marker labels use the same icon at their existing faint opacity.


## 0.10.22
Marker list locks now appear before the inclusion checkbox, with a small gap between the controls.


## 0.10.23
The dropdown beneath the marker list side buttons controls visibility of Lock, Include In Solve, Reprojection Error and View Count. All four default to visible. Choices are saved per project and do not alter marker settings.


## 0.10.24
Floor Perpendicular Axis now has compact horizontal X/Y/Z buttons to the right of its label.


## 0.10.25
Floor Height Marker and Floor Perpendicular Axis use a wider, aligned label column to reduce text truncation.


## 0.10.26
Reconstruction's Show Floor Viewer supports Plane, Cube and Cylinder with both floor-definition methods, plus Defining Triangle for Three Markers only. Solid previews have independent Size (width/diameter) and Height multipliers relative to the local floor reference. Their floor-contact face is amber; other faces are translucent blue. These controls change only the visual preview, not calibration or scene geometry. Perspective Match is unchanged.


## 0.10.27
Fixed garbled play symbol, missing-coordinate dashes, navigation bullets and progress ellipses. Source uses Unicode escapes for these characters to avoid encoding corruption.


## 0.10.28
Floor Height Offset and viewer controls are grouped in collapsible Extra Settings. Triangle is renamed. Cube has Length and Width side by side, then Height. Cube and Cylinder have two side-by-side planar axis offsets below Height; these move only the viewer. Existing cube Size values initialize both dimensions.


## 0.10.29
Extra Settings is now a plain left-aligned disclosure row, using title case and the existing floor background without an enclosing box.


## 0.10.30
Subsection headings use title case; main workflow headings retain uppercase text.


## 0.10.31
Extra Settings keeps its plain disclosure header and shows a theme-styled background behind its contents only while expanded.


## 0.10.32
Scale and Orientation uses native full-width disclosure panels, allowing Extra Settings to show borderless theme shading only while expanded. Saved expanded states are preserved.


## 0.10.33
Restored the 0.10.31 section layout, including boxed Extra Settings contents, at user request.


## 0.10.34 - 3D Viewport Fine-Tuning
After generating a reconstruction, the Image Construction sidebar tab offers live Move, Rotate and Uniform Scale for its cameras and marker empties together. Pivot choices list World Origin and 3D Cursor first, followed by generated markers. Cursor position is captured on selection; Use Current Cursor Position refreshes it without moving the reconstruction. Changing pivot preserves placement and starts a fresh set of transform controls.

Align Axis rotates the line between two markers onto positive X/Y/Z around the selected pivot. Align Floor rotates a three-marker plane onto the selected perpendicular axis and places it at coordinate zero along that normal. Rotate Around Marker Axis applies the entered angle about the line between two markers. Alignment operations accumulate separately from the live controls; Reset Fine-Tuning restores the generated baseline.

Updating a reconstruction with non-default fine-tuning displays the untuned updated scene and asks Apply Previous or Reset To Defaults. Previous control values, pivot and accumulated alignments remain available until resolved, including across repeated updates and file reloads. First creation and identity transforms do not prompt. Unrelated scene objects are untouched. Shared, parented or constrained generated objects must be made independent before fine-tuning.


## 0.10.35
Every Create / Update requests the Image Construction sidebar tab. Activation waits for the sidebar to draw and for a 3D Viewport to become available when returning from the image workspace.


## 0.10.36
The 3D Viewport workspace shortcut and Fine-Tuning share one Image Construction sidebar tab.


## 0.10.37
Explicit viewport panel ordering places the Image Construction workspace shortcut above Fine-Tuning.


## 0.10.38
Fine-Tuning includes Scale By Two Markers beneath Uniform Scale. Select two generated markers, inspect Current Distance, enter Desired Distance and Apply Scale. All generated cameras and markers scale together about the selected pivot. The adjustment participates in update/reapply/reset. Identical or coincident markers cannot be used.


## 0.10.39
Fine-Tuning pivot and marker fields have eyedroppers for viewport picking. Click near the center of a generated marker, including selection-locked markers. The header identifies the candidate. Empty-space clicks keep picking active; Escape/right-click cancels. Only the active project's visible generated markers can be picked.


## 0.10.40
Fine-tuning marker and pivot choices show actual generated object names, matching the Outliner even for existing suffixed or renamed objects. Final names are assigned after old reconstruction objects are removed, avoiding transient update suffixes. Generated marker objects use project marker names without an IR prefix; genuine global Blender name collisions may still require a suffix, which the fields display consistently.


## 0.10.41
The viewport marker eyedropper shows a cursor-adjacent name tooltip for a valid candidate. It follows the cursor, stays within viewport bounds and disappears on empty space, selection or cancellation.


## 0.10.42
The 3D Cursor pivot follows cursor movement automatically. Moving the cursor preserves reconstruction placement and transform control values; subsequent rotation/scaling uses the new position. The manual cursor-refresh button is removed.


## 0.10.43
Scale By Two Markers is now a checkbox toggle. Enabled: Uniform Scale is disabled and marker-distance controls are active. Disabled: Uniform Scale is active and marker-distance controls are greyed out. Switching methods preserves current transforms.


## 0.10.44
Desired Distance scales the generated reconstruction live when Scale By Two Markers is enabled and both markers are valid. The Apply Scale button is removed. Choosing a pair or switching scale methods initializes Desired Distance from the current measurement without resizing the scene.


## 0.10.45
Reset Fine-Tuning asks for confirmation before clearing adjustments. Cancelling preserves the current placement.


## 0.10.46
Reset Fine-Tuning uses native red alert styling and retains its confirmation dialog.


## 0.10.47
Align Axis has a swap button beside its two marker fields. Swapping reverses their order without moving the reconstruction until Align Axis is clicked.


## 0.10.48
Removed the redundant Current Distance label from live marker-based scaling.


## 0.10.49
Fine-Tuning floor axis uses compact X/Y/Z buttons with more space for its label.


## 0.10.50
Align Axis includes a live Angle control around the line between its selected markers. The separate Rotate Around Marker Axis section and button are removed. Changing or swapping the marker pair starts a new zero angle without moving the reconstruction.


## 0.10.51
Align Floor owns independent marker selections. Existing shared choices are copied once on upgrade; axis swaps and floor edits no longer affect each other. Removed Alignment Adjustments Applied text.

### 0.10.52
- Align Axis now rotates and translates the reconstruction so both selected markers lie directly on the selected world axis, preserving their spacing and placement along that axis.

## 0.10.53
Align Axis now aligns the marker projection within the floor plane, rotating around Floor Perpendicular Axis and shifting sideways only. Marker heights and the existing floor orientation are preserved. A target matching the floor normal or markers with coincident floor projections are rejected without moving objects.

## 0.10.54
Align Floor appears before Align Axis. Axis choices follow Floor Perpendicular Axis and show only the two directions within that plane. Changing the floor direction retains a valid axis choice or automatically selects a valid replacement without moving objects. Marker selections remain independent.

## 0.10.55
Selected fine-tuning marker fields have an X button beside the eyedropper to clear the selection. Clearing a marker pivot returns to World Origin without moving the reconstruction.

## 0.10.56
Reconstruction Axis includes Use Axis Midpoint as Origin, off by default. The axis-marker midpoint is projected onto the defined floor (including Floor Height Offset) and used as origin. The separate Origin section is disabled while its saved selections and offsets are retained. Direction Axes floor mode continues to use its own origin controls.

## 0.10.57
Origin can still expand and collapse while Use Axis Midpoint as Origin is enabled; only its settings are disabled.

## 0.10.58
Origin title is greyed out when axis-midpoint origin is active; its disclosure arrow remains clickable.

## 0.10.59
Floor viewer plane, cube and cylinder are anchored to the defined origin, including Axis Midpoint origin. Planar viewer offsets are relative to that origin. Triangle remains tied to its three defining markers. Older saved previews use the same origin anchor.

## 0.10.60
Floor Method includes None: two axis markers are required to apply orientation without a floor constraint. Plane, Cube and Cylinder remain available at the defined origin; Triangle is unavailable. Floor markers and guides are retained when switching methods. Existing projects and default Three Markers selection retain their behavior.

## 0.10.61
None floor mode includes live Floor Tilt around the selected alignment axis. Flip Floor Up Direction rotates a half turn about that same axis; Floor Height Offset moves the reference viewer plane. Missing, unreconstructed or coincident axis markers show a red warning and disable Apply Orientation and manual floor controls until a valid pair is selected.

## 0.10.62
None mode enables Floor Perpendicular Axis. Its selected axis is disabled in the alignment-axis choices; changing the floor normal or switching into None automatically replaces a conflicting alignment axis.

## 0.10.63
Conflicting alignment axes automatically switch to an available axis on assignment, add-on enable and project load, including older saved selections.

## 0.10.64
Viewport Fine-Tuning shows all three alignment axes. With no floor markers, Align Axis uses full 3D alignment. With three assigned floor markers it preserves floor-plane heights. Incomplete/invalid floor selections and axes matching the floor normal are rejected with a visible warning, without moving objects.

## 0.10.65
Fine-Tuning button-action errors appear in a native popup near the cursor instead of a persistent warning at the top of the panel.

## 0.10.66
Reconstruction regression audit: fixed image-list drawing attempting to access a marker-only lock property on image entries. Updated obsolete regression expectations and a thumbnail fixture that retained invalid collection references while appending entries. Perspective Match implementation unchanged.

## 0.10.67
Perspective Match default guide segments have separate endpoints, with a gap between the two axis families. Guide directions are unchanged. Applies to new setups and Reset Guides; existing saved placements are retained.

## 0.10.68
Perspective Match origin defaults to the image center on new setups, import and Reset Guides. The Image section uses Blender's native searchable image datablock selector, with Open for disk images. Selecting or clearing an existing image updates the canvas and match state; existing guide placements remain intact when choosing a datablock.

## 0.10.69
Perspective Match uses Axis A/B labels and a Reconstruction-style 3D viewer: Plane, Cube and Cylinder, opacity, dimensions, height and planar offsets. The remaining axis determines the normal automatically. Solids highlight the base face at the origin. Removed the redundant guide-drag hint; legacy grid previews migrate to Plane.

## 0.10.70
Perspective Match viewer has independent XY/YZ/XZ floor-plane buttons and Flip Floor Up Direction. Plane choice controls the viewer normal and offset labels; flipping reverses solid height while retaining the base at the origin. Camera matching and Axis A/B are unchanged.

## 0.10.71
Removed the separate Perspective Match viewer flip control. Solids extend along the selected plane's positive normal and follow the matched world axes. Added a Floor Plane label above XY/YZ/XZ.

## 0.10.72
Perspective Match origin gizmo supports an Enable Origin Gizmo toggle or temporary Ctrl-left-drag. Drag O freely or an axis shaft/arrow along its projected direction; Shift reduces movement to one tenth and Esc/right-click cancels. Other perspective handles are untouched in gizmo mode.

## 0.10.73
Origin-axis dragging now follows a 3D axis with changing depth, while viewer dimensions remain fixed. Moving farther toward a vanishing point shrinks the guide naturally. Known-distance references follow the moved origin to preserve physical scale. Cancellation restores depth and viewer scale as well as the original handles.

## 0.10.74

Always show Create New Project above both tools, retain the previous scene’s active project, remove the close X, and clarify scene switching and creation confirmation.

## 0.10.75

Move Origin replaces Enable Origin Gizmo. Editable world-axis Origin Position X/Y/Z values track displacement from the starting placement; Reset Origin Position restores it. The reference starts at the current placement for older projects and rebases when calibration inputs change. Free and axis origin movement preserve known-distance calibration and fixed viewer dimensions. Contextual bottom status text follows hover targets, Ctrl/Shift origin controls, marker locks, floor-guide handles, thumbnails, and active drags. Native hints remain in unrelated editors and sidebar controls.

## 0.10.76

Adaptive status hints now use Blender native mouse icons and only describe currently available mouse actions. No keyboard shortcut instructions or inactive-action messages are displayed. Modifiers update the mouse action labels, and navigation follows the Image Editor keymap. Active drags show mouse movement, release to confirm and right-click to cancel. Reports, running jobs and status statistics remain visible.

## 0.10.77

Known Distance uses independent D1 and D2 endpoints. Drag either endpoint along the selected axis’s perspective line, or drag the line body to move the measurement without moving the origin or viewer. Length is unsigned; either direction along the axis is valid. The initial measurement uses the origin’s optical-depth plane as a reference; subsequent origin movement preserves the measurement’s depth and image placement. Changing the known length updates scale. Old O–D setups retain their placement once and become independent. Invalid short lines can be recovered by dragging an endpoint.

## 0.10.78

Match Camera includes an optional Import 3D Guide Mesh checkbox (off by default). Create / Update Camera also creates or updates a mesh from the current visible Plane, Cube or Cylinder, with identical dimensions, offsets, floor plane and origin placement. Updates reuse the project guide object. Unchecking leaves any previously generated mesh untouched. The option is disabled while the 3D guide is hidden. Shared objects and mesh datablocks are preserved when creating an independent update.

## 0.10.79

Known Distance now lies on the plane formed by Axis A/B through the guide floor-face center, replacing the optical-depth assumption. Distance Axis is limited to A or B; incompatible saved selections fall back to A. Whole-line dragging intersects that plane and preserves the measured length. Edge-on or behind-camera configurations report an error instead of an ambiguous scale. Create / Update translates the camera and optional mesh together so the guide floor-face center is world zero, preserving image projection. This also applies when the mesh is not imported or the guide is hidden. Floor-plane and offset changes update calibration. The selected measurement must represent a real edge on that reference plane.

## 0.10.80

Known Distance now uses the camera-facing guide face parallel to Axis A/B, rather than the plane through its center. The solve includes the guide radius dependence on camera distance, so measurement and exported mesh share the same face and metric scale. Guide dimension and shape changes refresh calibration. Whole-line dragging uses the solved face plane. Plane guides must be parallel to Axis A/B; cylinder caps are supported, while curved-side measurements require a cube. Non-visible or degenerate face configurations report an error. World origin remains the floor-face center.

## 0.10.81

3D guide Length, Width, Height and plane Size now display actual dimensions using Blender scene length units. Cylinder Size is labeled Diameter. Existing guides retain their proportions; entering a dimension freezes the current guide basis so recalibration cannot silently multiply the entered size. Scene unit system and unit scale are handled by Blender’s LENGTH properties.

## 0.10.82

Automatic lens sensitivity is checked using one-image-pixel endpoint perturbations. Unstable arrangements show a warning to use a known lens or clearer converging guides; this diagnostic is not a confidence interval or proof of accuracy. Known Distance remains available for scale. Guide dimension labels follow the actual world axes (X/Y/Z Size). Match Camera flags outdated exported camera/guide state; geometry export signatures also track guide changes that do not affect camera calibration. No focal length is silently substituted.

## 0.10.83

Optional Anchor Guide Face under the Cube guide holds its camera-facing face on the Axis A/B reference plane. The cube extends away from that plane; changing the perpendicular dimension moves only the opposite face. D1/D2 remains on the anchored face. Camera and optional mesh exports preserve the preview and retain the actual floor-face center as world zero. Disabled by default to preserve existing project behavior.

## 0.10.84

Removed Anchor Guide Face. Guides use standard placement, with exported origin at the floor-face center.

## 0.10.85

Drag origin axes directly without Ctrl or a toggle. Added a Lock Guidelines icon beside Show Guides to protect Axis A/B handles while positioning the origin. Mouse hints follow the available actions; Shift fine movement and cancel remain supported.

## 0.10.86

Lock Guidelines is a full-width labeled toggle. Locked handles slide along their original line to extend or shorten it, preserving perspective; endpoints cannot cross or collapse. Origin axes remain directly draggable.

## 0.10.87

Known Distance can use any of the six actual cube faces independently of Axis A/B. Measurement Face labels show the plane and positive/negative side. Distance Axis is restricted to that face. Automatic retains existing saved behavior.

## 0.10.88

Removed Known Distance, measurement faces, reference handles and distance-based solving. Scale and placement use Camera Depth and guide dimensions.

## 0.10.89

Fixed an upgrade panel error: retired distance settings are migrated during matching/refresh, never while drawing the UI.

## 0.10.90

Reordered perspective controls after Show Guides: Lens, Drag Target, Principal Point, Lock Guidelines, Reset Guides. Renamed Nearest Handle to All Handles.

## 0.10.91

Fixed P. Match origin gizmos overriding a specific Drag Target when handles overlap. Principal Point and Guide Handles now respect the selected target; hover hints agree. Updated stale Axis A and Floor Plane tooltips. Broad Windows/Blender 5.2 regression audit completed.

## 0.10.92

New P. Match guides keep their real dimensions when Camera Depth changes. Newly created Image Construction workspaces start with a wider sidebar; existing layouts are preserved. The existing marker lock/unlock button and locked-marker notice sit above the marker list. The floor-axis lock warning appears at the top of Floor with a Lock All Markers action.

## 0.10.93

New Image Construction workspaces use a 380-pixel sidebar. Existing workspace widths are preserved. The locked-marker notice uses red alert text above the existing unlock button.


## 0.10.94: Fixed Reconstruction Canvas

Reconstruction projects use one fixed image canvas. An initial batch with differing
image dimensions shows Match Image Canvases above the Images section. Marker editing,
solving and reconstruction creation remain unavailable until matching is complete;
image management remains available. The initial canvas uses the image with the
largest pixel area (width breaks ties). Uniform-size batches establish it directly.

Images are fitted uniformly and centred, with transparent margins where necessary.
Original files are never overwritten; fitted images are packed into the blend.
Different resolutions of the same aspect ratio scale uniformly without margins.
Later imports adapt to the existing canvas, even when larger; existing images and
markers stay unchanged. Removing all images does not reset the project canvas.
Create a new project to establish a different canvas. Legacy heterogeneous projects
can be matched too: their marker coordinates and floor guides are transformed, and
they must be solved again.

Known/approximate lens values keep their source-image meaning. Focal lengths in
pixels and automatic-lens/coverage checks account for fitted image content rather
than padding. Create / Update Reconstruction sets the scene to the project canvas
with square pixels, so generated cameras share the same framing on timeline and
manual camera switches. Manually changing scene render aspect afterwards changes
camera framing; Create / Update or Look Through restores the project dimensions.

Matching involves resampling; upscaling adds no photographic detail. Cropped inputs
still require a centred principal point under the current calibration model.


## 0.10.95: Bounded Reconstruction Search

Solve Reconstruction uses a 30-second cooperative search budget. Before lens fitting,
it checks that each image has eight fitting markers shared elsewhere, the image
groups are connected by shared markers, and at least one starting pair has twelve
shared fitting markers. These necessary checks do not guarantee calibration.

Starting groups have a ten-second attempt budget in the short search. Bundle
refinement can abandon a group after at least three seconds and sixteen accepted
iterations with negligible improvement while residual errors remain high. Low-error
convergence is not rejected by this stagnation check. Slow groups are deferred rather
than declared impossible. Status includes elapsed time and attempt number.

When the budget ends or slow groups remain deferred, Continue Trying (2 minutes)
appears in Solve Reconstruction. It skips previously completed failed groups and
retries unfinished/deferred groups with up to thirty seconds per attempt. It does not
resume an optimizer halfway through an iteration. The previous solution is preserved.
The continuation is session-only and applies to identical input; editing calibration
input starts a fresh search. Reloading the blend or disabling the addon clears it.

Timing checks occur between numerical operations. A running native-library call can
briefly exceed the budget. A time-limited search means no solution was found within
the budget, not proof that the image set is unsolvable. Escape still cancels.


## 0.10.103: Smaller-overlap fallback

Starting pairs are tried in descending overlap order, with eight shared fitting
markers now supported instead of a hard twelve-marker gate. Automatic lenses
use the eight-point fundamental-matrix initializer; additional cameras require
six shared fitting markers for pose estimation. Initialization and final structure
require at least six geometrically valid reconstructed fitting markers. Existing
reprojection, depth, lens, cancellation, and time-budget checks remain active.
A validated partial reconstruction may be returned when subsequent cameras cannot
be added, provided the requested scale can be applied. No weak-result label is added.


## 0.10.104: Image marker pickers

Marker reference fields in Scale, Floor (including Floor Height Marker), Axis and
Origin now include an eyedropper. Click it and then click a visible image marker
to assign its name. Locked markers can be picked without moving them or changing
the active marker. Empty clicks keep the picker active; Esc/right-click cancels.
Panning and zooming remain available. Existing disabled fields remain disabled,
and pickers cannot start while solving.


## 0.10.107: Progressive and Custom solving

Progressive (the default) starts with the existing 3 px solver tolerance, then
tries 6, 12, 24 and 48 px after unsuccessful searches. A complete result ends
the search immediately. Valid partial results are retained while later stages
try to add cameras. Custom uses the chosen fixed Solve Tolerance and Minimum
View Angle without automatic relaxation. Existing non-default solver settings
select Custom automatically.

Both modes have a shared two-minute initial budget. Individual attempts have no
fixed time cutoff; high-error refinement that stops improving can still be deferred.
Esc cancels. Continue Trying adds another two minutes and remembers unfinished
stages and previously rejected starting groups. As before, budget checks are
cooperative between numerical operations.

Color Tolerance only changes diagnostic colors in markers, lists and thumbnails.
It is independent of the solve inputs and does not invalidate a result or pending
continuation. Solver checks for invalid geometry remain in place.
