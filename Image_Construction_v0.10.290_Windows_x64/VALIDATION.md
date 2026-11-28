# Validation - 2026-10-14

Environment: Blender 5.2.0 LTS on Windows x64, Python 3.13.13, NumPy 2.3.4; bundled SciPy 1.18.1, OpenCV headless 5.0.0.93 and Pillow 12.3.0.

All 15 numerical tests pass: exact geometry and camera recovery, noise/outlier handling, planar and ambiguous-lens rejection, known/approximate/unknown lenses, scale/orientation, invalid input, disconnected views, cancellation, and partial visibility. The new partial-visibility fixture calibrates a fourth unknown-lens camera with only ten observations after solving an overlapping subset and compares geometry against independent ground truth.

Blender integration passes: image import, solving, creation/update, preservation of user objects, stale-result rejection, camera projection convention, UI property/icon validity, packed images, save/reopen and registration cleanup. New assertions compare every generated object's world matrix and visibility across camera cuts; reject animation, parenting and constraints; check transform locks; and verify timeline bindings survive reconstruction replacement.

The Mercedes file is independently reopened and checked for all seven camera cuts, packed images, one unique empty per reconstructed feature, static matrices/visibility and Blender projections within 0.02 pixels of solver predictions. This verifies Blender matches the solver; it does not prove the annotations or geometry are accurate.

The Mercedes case now uses the public automatic solver without supplied camera poses or lenses. Two clean runs reproduced 3.503979 px fitting RMS and 16.283904 px held-out-view checkpoint RMS at 2560 x 1440. There are 35 reconstructed features, 7 unreconstructed fitting features and 15 excluded observations among reconstructed features. The annotations are imperfect. Seven distinct source views are used; five horizontally flipped duplicates are omitted. The former guided demonstration is retained but superseded by Mercedes_AMG_One_Static_Calibration.blend.

This remains experimental: no pixel-perfect claim, measurement certification, broad real-camera survey, lens-distortion/off-centre-crop calibration, or complete ImageModeler parity. Automatic feature matching, mesh creation and texturing are outside this milestone.


0.4.2: Tested synchronous follow in Blender 5.2's graphical editor with square, portrait and landscape images, zoom ratios 0.5/1/2, repeated cycling and intervening pans. Selected observations landed within two screen pixels of the visible canvas centre (Blender pixel rounding). Verified magnifier rendering using a generated colour grid and tested the modal press/move/cancel/release paths, including observation restoration and preview cleanup. Existing editor drag/count tests passed. These checks do not measure disk/GPU loading latency for large client images.

0.4.3: Blender timeline regression tests passed for image-list order, frame-by-frame camera switching, repeated rebuilds without duplicate markers, solved subsets, preservation of user notes and camera cuts, preview range and generated-marker ownership after saving/reopening a .blend.

0.5.0: All 15 numerical solver tests and Blender integration checks passed. New tests cover X/Y/Z alignment, right-handed orthonormal frames, midpoint/explicit origin, floor orientation, reversal and invalid selections/geometry. Blender tests verify Apply Orientation, projection invariance across all demo camera/point pairs, repeated application without drift, modern orientation through the full solver and rejection of changed calibration inputs. Inspected graphical axis and translucent floor previews in Blender 5.2. Tested geometry uses synthetic data; accuracy still depends on the user's calibration and reference selections.

0.5.1: Blender tests passed for two-, three- and four-feature centroid origins, centring at zero, unchanged camera projections, repeated application without drift, missing/duplicate origin rejection, and full solve/create with a four-feature origin. Prior axis/floor geometry checks also passed.

0.6.0: All six normal/second-axis combinations tested for orthonormal right-handed frames, shifted floors, projected single/averaged origins and tangent-only origin offsets. Blender tests verify automatic axis-conflict resolution, live height and origin offsets, unchanged camera projections across all demo views, and reconstruction creation. Camera near-plane and image-boundary clipping tested; ground-grid preview visually inspected. Updated average-origin tests cover projection onto the floor; existing Blender integration checks passed.

0.6.1: Rechecked ground orientation/offset/projection tests and visually inspected the compact square. Added regression checks that distant reconstructed points cannot inflate the preview and that changing preview size leaves the calibration fingerprint valid.

0.6.2: Triangle vertices verified against the reconstructed floor features at zero height, projected onto offset planes for all three normal axes, without changing source points. Shape switching preserves the calibration fingerprint. Ground regression suite passed and triangle preview visually inspected in Blender 5.2.
Added explicit image-coordinate projection checks after visual inspection revealed a vertical inversion in the prior polygon overlay; corrected for both square and triangle.

0.7.0: Tested quality thresholds and boundary values, rejection-rate downgrades, checkpoint handling, stale-result clearing, point hit testing without mutation, row-specific deletion and preservation of the active row, empty lists and registration cleanup. Graphical tests dispatch actual right-click events inside and outside Start Work and verify feature selection; visually inspected status icons and coloured marks with deliberately varied disposable report data. Editor drag/count and complete Blender integration tests passed. Run tests/quality_ui.py with --enable-event-simulate for graphical checks.

0.8.0: Tested empty-project creation/isolation, legacy discovery, close versus delete, dropdown switching, rename and save/reload of multiple projects. Deleting a disposable test project preserved the other project. Graphical tests used real mouse/key events to verify automatic placement, one-step undo, drag cancellation, arrow navigation, closing disables interaction, and reopening restores the selected image. Inspected active and inactive panel layouts. Full Blender reconstruction/persistence checks passed. Run tests/project_ui.py with --enable-event-simulate for graphical tests.
0.8.1: Visually checked active and closed header layouts against the requested sketch. Project selection, rename, close/reopen, save/reload and deletion-isolation tests passed, along with graphical automatic marking/undo/navigation checks.


0.9.0 (2026-10-17): All 15 numerical solver tests and Blender integration tests passed. New layout_workflow.py verifies post-solve scale, repeat scaling without drift, unchanged camera projections, live floor/axis flips, scaling after orientation, reset/reapply, legacy result metadata migration, Default/Custom settings, presentation-only collapse state and rejection of stale geometry. Ground overlay, quality selection and project-space persistence suites passed. A separate graphical Blender instance verified the collapsible panel, the image-check confirmation and asynchronous solving after confirmation; screenshots inspected. Tests use synthetic geometry and disposable projects, not the user's open file.

0.9.30: Graphical Blender 5.2 test with 14 image entries passed thumbnail click selection, mark preservation, wheel scrolling without selection changes, list/arrow synchronization and wraparound, follow zoom preservation, visibility toggle, save/reload, project close and handler/keymap cleanup. Thumbnail rendering inspected; existing quality/selection regression passed.

0.9.31: Graphical event tests passed horizontal/vertical movement, length resizing increasing visible count, corner thumbnail scaling, separate layout memory, drag cancellation, .blend persistence, current-orientation-only reset, visible bounds and no accidental mark edits. Existing thumbnail navigation/persistence regression passed.

0.9.32: Mixed portrait, square and landscape graphical tests verified shared height, preserved image aspect ratios, exact default strip fit, hover event handling and all four corner scaling in both orientations. Rounded previews inspected. Existing layout memory/reset/save and thumbnail navigation/follow/mark-protection checks passed.

0.9.33: Mixed-aspect graphical checks passed common vertical width/common horizontal height, preserved image ratios, expansion/contraction at 49% versus 51% in both orientations, exact snapped lengths, all eight corner resize combinations, and existing layout memory/persistence/reset checks.

0.9.34: Fixed strip expansion at the end of the image list by adding preceding images while retaining the last image. Graphical tests passed shrink/re-expand from both horizontal and both vertical edges, selection changes, and the mixed-aspect 49/51% snapping regression.

0.9.35: Separate press/move/release graphical tests verified continuous intermediate lengths, clipped partial thumbnails and release-only snapping below and above 50% in horizontal and vertical orientations. End-of-list edge expansion regression passed.

0.9.42: Blender 5.2 checks passed for individual and bulk image datablock deletion (including packed data), shared-project preservation, selected UID and valid solution preservation after reordering. Simulated UI clicks verified both list grips with click/move/click placement and direct thumbnail dragging in horizontal and vertical layouts. True sidebar press-and-drag is not included; the native control experiment was discarded.


0.9.43 supersedes 0.9.42 image deletion: individual and bulk removal now retain image datablocks, including packed data, through save/reopen. Blender 5.2 tests pass for duplicate naming, mode and calibration preservation, independent marker edits and scene objects, camera bindings, new ownership IDs, reconstruction update without changing original objects, and save/reopen persistence.


0.9.44: Replaced sidebar list grips and per-item X buttons with selected-item minus and up/down controls. Blender 5.2 tests pass for both list orders, stable selection, valid calibration, boundary rejection, selected-item removal, retained images and registration cleanup. Rendered both expanded lists to verify native controls. Thumbnail drag ordering remains available.


0.9.45: Simulated Blender 5.2 UI verification passed for ghost GPU rendering, horizontal reordering/release, vertical reordering/Escape cancellation, ghost cleanup and valid calibration. Captured and inspected the drag preview.


0.9.46: Image Construction branding and mode-in-header layout. Blender 5.2 registration and unregistration passed. Existing extension ID and project settings retained.


0.9.48: Blender 5.2 tests passed for unique display-name edits, preservation of scale references and valid calibration, duplication of marks and selected entry, asymmetric pixel and mark mirroring, source preservation, double-flip restoration and packed save/reopen persistence. Native inline name fields were exercised using Ctrl-click and text input for both images and markers; the event simulator does not expose a DOUBLE_CLICK event. List control rendering checked, including duplicate and horizontal-flip icons.


0.9.49: Protected-extension tests passed for basename edits, replacement-extension input, duplicate numbering before the extension and unchanged source paths. Image action regression tests passed, including packed flip persistence. Removed redundant Marker Name field.


0.9.50: Verified in a factory-startup Blender 5.2 UI that first creation places Image Construction after the existing workspace tabs. Moved it to the front manually and reopened it; its chosen position remained unchanged. Single Image Editor workspace setup passed.


0.9.51: Factory-startup UI test confirmed first workspace creation opens a single Image Editor with active_panel_category set to Reconstruction. Screenshot checked for the visible Image Construction panel and New Project control. Workspace remains last on creation.


0.10.0 Perspective Match: new independent numerical solver and UI module. Verified all three axis-pair choices with automatic and fixed lens, reference-distance scale, landscape/portrait images and manual off-center principal points. Camera matrices and focal values recover synthetic ground truth; independent Blender world_to_camera_view projections agree within 0.01 pixels. Invalid short guides and stale results rejected. Simulated UI verified visible guides, endpoint dragging, cancellation, stale-result disabling and isolation from multi-view observations. Project tests verified live settings, real image import, project duplication with independent cameras, original-camera preservation, close/reopen and packed save/reopen persistence. Existing reconstruction list ordering/calibration regression checks pass. Packed demo opens in the dedicated workspace with our sidebar selected. Real-world photography accuracy remains dependent on guide placement, crop, lens distortion and valid parallel/perpendicular scene edges.

0.10.1: Blender 5.2 tests verified live results without a prior solution, import/reset, enabling Live Match, recovery from invalid guides, and viewport clipping including vertical and degenerate lines. Numerical camera regression passed all axis pairs, lens modes, portrait/landscape and off-center principal points. Simulated dragging verified a valid result before mouse release, cancellation and isolation from reconstruction observations. Faint guide extensions visually inspected in the Image Editor.

0.10.2: Blender 5.2 numeric camera tests passed all axis pairs, lens modes and principal-point cases. Always-live recovery, saved-project refresh, opacity independence from camera calibration and handler unregister verified. UI event simulation verified matching before drag release and cancellation. Screenshot inspected at image opacity 0.35: image faded, guides retained, obsolete controls absent.

0.10.3: Full add-on register executed inside Blender 5.2 _bpy_restrict_state.RestrictBlend, followed by scene refresh and unregister, for two cycles. Verified pending refresh timer and load handler cleanup. This exercises the installation restriction missed by previous direct registration tests.

0.10.4 reverse-direction verification: 144 synthetic cases passed across all six ordered axis pairs, automatic/fixed lens, landscape/portrait/off-center principal points and all four reverse combinations. Verified right-handed rotation, expected camera center, projected positive-axis direction, toggle restoration and Blender camera projections within 0.01 pixels. Known-distance references correctly reject the negative-axis side and recover after moving the endpoint. No implementation change required.

0.10.5: Restricted registration test passed. All 144 reverse-direction scenarios passed through the signed dropdown properties, including Blender camera reprojection within 0.01 pixels. Verified legacy axis/reverse values map to signed controls; box has 12 edges, each grid has 22 coplanar lines; large previews remain clipped to the viewport. Simulated live drag/cancel passed with box preview enabled. Box and signed-control screenshot inspected.

0.10.6: Blender 5.2 floor-guide tests recovered a known floor normal using parallel edges at different elevations. All six floor-normal/second-axis combinations, height anchors and offsets passed. Rigid orientation preserved projection in every calibrated camera. Guide edits preserve the calibration fingerprint. Stable marker links followed moved marks, survived rename, detached in place and rejected missing marks. Zero-length guides rejected. Saved/reopened fixture retained valid orientation with absolute image paths. Simulated Image Editor dragging passed snap-to-marker, Escape rollback, drag-away detach and preservation of all calibration observations. Floor-guide/plane UI screenshot inspected. Existing ground-plane suite passed marker floors, all axes, projected origins, triangle/square overlay and clipping. List ordering and restricted extension registration regressions passed.

0.10.7: Removed five placements from one image and actually recalibrated the fixture. Verified missing-view projections, guide linking to projected points, placed-mark priority, orientation invariance, stale-calibration and floor-method gating, save/reopen and unchanged observation count/data. Blender UI simulation passed snapping to a projected marker, Escape rollback and dragging away to detach. Faint overlay screenshot inspected. Restricted-registration test passed.

0.10.8: Assign/change/clear floor height marker regression passed in Blender 5.2: current solution remains valid, calibration fingerprint and diagnostic reports unchanged, every camera projection unchanged, projected references retained. Restricted registration passed.

0.10.11: All six live floor-normal/second-axis combinations retained a current result, unchanged calibration fingerprint/reports and unchanged camera projections. Verified guide colors for each combination, reversed/swapped direction vectors and neutral oblique edges. Restricted registration passed.

0.10.12: Verified all six normal/swap combinations, preserved calibration diagnostics and projections, independence from hidden legacy axis-marker selections, all reverse combinations with determinant +1 and repeatable restoration. Existing Three Markers ground-plane regression suite and restricted registration passed.

0.10.15: Verified eight distinct default endpoints, valid-extension gating and rejection of degenerate guides. Blender simulated drag/snap/detach/cancel passed; screenshot inspected for separated handles and faint extensions. Restricted registration passed.

0.10.16: Repeated Three Markers / Direction Axes switching retained a current orientation and identical calibration diagnostics. Incomplete orientation kept diagnostics; an actual observation edit invalidated them. Restricted registration passed.

0.10.17: Valid floor-method switches clear the notice; incomplete floor markers produce a specific warning while retaining calibration colors. Blender UI screenshot verified placement above both orientation buttons and light-blue header indicator.

0.10.18: Orientation notice regression passed in Blender 5.2. UI screenshot verified red error text and icon in the box above both buttons, plus the header error indicator. Calibration marker colors remain intact.

0.10.19: Blender 5.2 regression passed for both Reconstruction/Perspective transitions, restoration over a stale displayed image, empty Perspective project clearing, and deferred callback rejection after another project switch.

0.10.20: Blender regression passed for locked placement/move/removal, mixed and bulk states, floor drag polling, unlocking and deliberate deletion. Simulated UI floor-axis drag/snap/Escape/detach passed with all markers locked and calibration marks unchanged. Panel screenshot inspected for row icons, bulk toggle, disabled coordinate edits and red warning. Restricted registration/repeated enable-disable passed.

0.10.21: Blender UI render completed and screenshot inspected with a locked marker label and unlocked surrounding markers. Padlock geometry avoids dependency on font glyph availability.

0.10.23: All 16 column visibility combinations passed with lock/inclusion state preserved and all defaults enabled. UI rendered without drawing errors; dropdown placement inspected. Restricted registration passed.

0.10.26: Cube/cylinder geometry tested across all three floor normals, contact face placement, independent width/height, and method switching. Blender UI cylinder preview rendered and screenshot inspected for highlighted base and controls.

0.10.28: Geometry checks passed for all normal axes, independent dimensions, old-size fallback and planar-only offsets. Blender screenshot verified Extra Settings, cube dimension rows and offsets.

0.10.34: Blender integration tests passed for baseline group transforms, marker pivots, pivot changes preserving placement, update/reapply/reset, repeated pending updates, defaults suppression, user-object preservation and save/reload. Axis/floor alignment tested on X/Y/Z; line rotation preserves both endpoint positions. Shared generated object detection rejects transforms before partial mutation. Restricted registration passed. Viewport pending and expanded-controls screenshots inspected.

0.10.35: UI test passed returning from Image Editor, opening a hidden sidebar and reselecting Image Construction after another tab was selected.

0.10.38: Verified target distances and uniform group scaling for world, cursor and marker pivots; repeated Apply Scale is stable; update/reapply restores the scale. UI rendered and screenshot inspected.

0.10.39: Simulated viewport test passed locked-marker pivot picking without transform changes, marker-field picking and Escape cancellation. Restricted registration passed.

0.10.40: Exact Outliner labels, marker-choice mapping, stable names across updates and renamed object labels passed. Two-marker scaling/update regression passed.

0.10.41: Simulated marker picking/cancellation regression passed. Hover tooltip screenshot inspected; cancellation removes its draw handler.

0.10.42: Verified dependency-graph cursor tracking without manual refresh, unchanged reconstruction and control values on cursor movement, and subsequent scaling about the new pivot. Two-marker scaling regression passed.

0.10.43: Two-marker scaling regression passed with the mode enabled; switching off/on preserves generated-object transforms.

0.10.44: Live desired-distance edits tested for world/cursor/marker pivots, uniform group movement, repeated value assignment, update/reapply and scale-mode toggling without jumps.

0.10.47: Swapping fields preserves transforms; Align Axis then uses the reversed direction; swapping back restores selection. UI render inspected.

0.10.50: Verified live angle rotation, stationary axis endpoints, idempotent angle assignment, return to zero, update/reapply and pair-swap reset without scene movement.

0.10.51: One-time migration, independent axis swap/floor edits, live angle preservation and alignment from dedicated floor markers passed. Restricted registration passed.

## 0.10.52
Blender background regression passed: both selected markers lie on world X/Y/Z for World Origin, 3D Cursor and marker pivots. Verified preserved marker distance, along-axis placement, a common rigid transform for all generated objects, repeated alignment stability and untouched unrelated objects.

## 0.10.53
Passed 18 Blender planar alignment cases covering every floor normal, in-plane target and pivot type. Verified marker projections on the world axis, unchanged heights for all generated objects, preserved floor normal, rigid group transform and spacing, repeated alignment stability, invalid normal target rejection without mutation and unrelated object preservation.

## 0.10.54
Blender checks passed for filtered in-plane choices, stable enum values, automatic valid fallback on floor changes and legacy settings, unchanged object transforms on selection changes, all 18 planar alignment combinations and independent floor/axis marker selections.

## 0.10.55
Blender regression passed: cleared each fine-tuning marker field independently and reset a marker pivot to World Origin, preserving every generated object transform and unrelated field selections.

## 0.10.56
Blender checks passed: midpoint-origin default off; origin payload override; all six floor-normal/axis combinations; midpoint projection including floor height offset; preserved marker heights and spacing; saved Origin settings restored on disable; Direction Axes mode unaffected.

## 0.10.59
Blender geometry checks passed for all floor normals: cube/cylinder bottom centers at the defined origin, planar offsets relative to origin, bases on the floor, and triangle coordinates retained at the defining marker projections.

## 0.10.60
Blender checks passed: None orientation on X/Y/Z, origin-centered reference viewer, positive local viewer scale, missing axis marker rejection, stored floor marker preservation, Three Markers default and legacy enum-value compatibility.

## 0.10.61
Blender checks passed for Floor Tilt and Flip across X/Y/Z: direction and midpoint retained, camera-space projections unchanged, repeated orientation stable, reference viewer height applied, and valid/missing/duplicate axis marker detection.

## 0.10.64
Blender checks passed for full 3D alignment on X/Y/Z with all pivot types when no floor is assigned, 18 floor-preserving combinations, stable repeated alignment, shared rigid transforms, unrelated object preservation, and rejection of incomplete floor selections and conflicting floor/axis directions without mutation.

## 0.10.66 — Reconstruction regression audit
40 automated suites (including 15 numerical solver tests), 13 graphical scenarios, 600 randomized orientation cases, fine-tuning lifecycle/save-reload, thumbnail fresh-process persistence and bundled-package solve/create checks passed. Fixed an image-list draw exception caused by a marker-only lock property. Corrected stale tests and an invalid collection-reference thumbnail fixture. Tested with Blender 5.2 on Windows using disposable synthetic projects; Perspective Match implementation was unchanged.

## 0.10.68
Blender checks passed for centered origin on new/reset/import, selecting and clearing existing packed/generated images, no duplicate datablocks, preserving guide coordinates, updating the image editor and isolating inactive scenes. Native image selector rendered without draw errors.

## 0.10.69
Blender geometry checks passed across all six Axis A/B pairs for Plane, Cube and Cylinder: inferred normal, origin-centered base, planar offsets, face counts, image/near-plane clipping, visibility memory, legacy enum mapping and unchanged camera-match fingerprint. Graphical drawing checked after fixing a loop-variable collision; no draw exceptions remained.

## 0.10.70
Blender checks passed for all XY/YZ/XZ plane, shape and flip combinations: unchanged base plane, correct signed solid height, plane-specific offsets, and unchanged camera-match fingerprint and Axis A/B.

## 0.10.72
Graphical Blender event tests passed: Ctrl-drag origin, Ctrl+Shift fine movement, axis-constrained dragging, Escape restoration, Ctrl-drag on unrelated handles does not edit them, and toggle-enabled dragging. Guide endpoints, distance endpoint and principal point stayed unchanged in every case.

## 0.10.73
Numeric checks passed for axis-ray intersection, translated camera center, fixed viewer dimensions and decreasing projected size with increasing depth for X/Y/Z, including known-distance scale. Graphical Ctrl/toggle dragging, axis constraints, fine movement, unrelated-handle protection and cancellation passed; axis cancellation restores both camera depth and viewer-unit size.

## 0.10.74 project creation and switching

Blender 5.2 background integration check passed: create Reconstruction then Perspective Match without closing; previous project remains active with its objects and fake user; operator and enum switching select the complete scene and correct Image Editor image; both headers always expose Create New Project and omit Close. Header checks use a layout recorder, not visual inspection.

## 0.10.75 origin controls and interaction hints

Blender 5.2: numerical XYZ edits, negative values, reset, gizmo/numeric synchronization, known-distance preservation and behind-camera guard passed. Existing perspective-depth regression passed. Separate graphical Blender instance passed seven simulated mouse cases (free, fine, axis, free/axis cancellation, miss and toggle). Graphical context assertions passed for guide/origin hover, Ctrl, toggle, hidden guides, locked/unlocked markers, hidden overlays and status cleanup. Floor/thumbnail hint paths were checked against their operator controls; not every keymap customization was exercised.

## 0.10.76 mouse status hints

Separate graphical Blender 5.2 instance: native icon identifiers, mouse-only labels, guide/origin hover, modifier changes, missing targets, locked/unlocked markers and cleanup assertions passed. Screenshot visually confirmed native mouse icons and compact labels in the bottom status bar. Re-ran seven origin gizmo mouse-event cases. Native Blender status draw remains the fallback outside tool interactions.

## 0.10.77 independent scale measurement

Blender 5.2 numerical checks passed for X/Y/Z perspective constraints, independent endpoint placement, repeated origin movement, scale changes, old payload compatibility, reset, legacy scene migration and save/reopen. Separate graphical instance passed endpoint dragging, whole-line translation, cancellation of all three operations, and recovery from coincident endpoints. Existing seven-case origin gizmo mouse regression and origin numeric controls also passed.

## 0.10.78 guide mesh export

Blender 5.2 integration check passed for Plane/Cube/Cylinder on XY/YZ/XZ: exact world vertex equality with viewer geometry, dimensions and offsets, expected vertex/face counts, outward solid normals and manifold topology, positive plane normals, repeated update reuse, disabled/unchecked behavior, shared mesh and scene isolation, and origin movement.

## 0.10.79 scale plane and exported origin

Blender 5.2: 36 synthetic 8.1 m measurements across all ordered Axis A/B pairs, both supported distance axes and all floor planes recover the correct metric length and plane placement. Exported camera projections checked using Blender world_to_camera_view, with and without mesh import. Mesh world vertices match the recentered preview. Hidden-guide export and incompatible axis fallback passed. Degenerate edge-on plane rejection checked. Seven graphical measurement drag/cancel/recovery cases passed. Tests use synthetic geometry; the user’s bus blend was not available.

## 0.10.80 actual-face scale regression

21 visible cube-face cases passed in Blender 5.2 across axis/floor combinations and fixed/adaptive guide size. Synthetic 8.1 m references were placed at actual mesh-edge endpoints, and exported mesh vertices, edge lengths, image projections and camera positions were checked. Cases without a camera-visible parallel face are excluded from this positive-case suite; the solver rejects that configuration. Measurement drag/cancel/recovery GUI checks passed. This supersedes the center-plane-only scale checks; the user’s bus blend remains unavailable.

## 0.10.81 guide length units

Blender 5.2 integration checks passed for actual mesh dimensions and LENGTH property metadata in Metric, Imperial and None, including scale_length 0.01. Cube dimensions checked on all three floor planes; plane width and cylinder diameter/height checked. Existing multiplier properties remain as compatible stored values behind the new unit controls.

## 0.10.82 match diagnostics

Replayed settings captured read-only from the user’s open IMT blend in a separate Blender process. The 30.2523 mm automatic match is flagged: one-pixel variations produce 27.2782–34.8940 mm. Stable default guides are not flagged; Known Lens bypasses the automatic diagnostic. Cache and stale-export checks pass for camera/geometry changes; opacity does not trigger a stale warning. The live scene was not modified.

## 0.10.83 anchored guide face

Blender 5.2: 18 ordered Axis A/B and floor-plane combinations passed fixed-face geometry, perpendicular resize, invariant camera/measurement placement, matching mesh export and floor-centered origin checks.

## 0.10.84 anchor removal

Blender 5.2 actual-face scale regression passed: 21 visible face configurations, fixed/adaptive dimensions, axis/floor combinations, and camera/mesh export with floor-centered origin. Anchor option and its geometry/measurement branches removed.


## 0.10.85 direct origin dragging

Blender 5.2 graphical mouse-event checks passed for direct free/axis movement, Shift fine movement, cancellation, locked guideline rejection and origin movement while guidelines are locked. Native mouse hints passed direct-origin and guideline-lock checks alongside Reconstruction hint regressions.


## 0.10.86 locked line resizing

Passed 24 endpoint cases across all eight handles: extend, shorten, and attempted crossing. Endpoints remain collinear and on their original side; lens and camera orientation remain within numerical tolerance. Minimum screen/image length protects against collapsed guides.


## 0.10.87 cube measurement face

Passed 36 explicit face/distance-axis cases across three floor planes with calibration axes unchanged; recovered camera placement, face coordinate, endpoint lengths and ray intersections. Existing 21 automatic-face/export cases also pass. Live user scene was not modified.


## 0.10.88 Known Distance removal

Passed removed RNA/handles, manual-depth response, reset and last-solved placement migration checks. Guide dimensions and camera/mesh export passed across all floor planes and Metric/Imperial/None units, including scale_length 0.01. Reconstruction distance controls remain unchanged.


## 0.10.89 upgrade panel repair

Reproduced Writing to ID classes in this context is not allowed in a graphical Blender panel with legacy distance settings. After moving migration out of payload reads, the same panel draws successfully with zero captured exceptions. Legacy depth migration, reset, and manual-depth regression also pass.


## 0.10.90 panel order

Verified source control order and preserved the ALL enum identifier while updating its label.

## 0.10.91 full audit (2026-10-18)

72 current test scripts passed after test maintenance and the drag-target priority fix. Includes 15 reconstruction numerical cases, 600 randomized orientation cases, image workspace and viewport event tests, project/save/reload isolation, units/mesh export, P. Match projection and mouse interactions, and extracted-package dependency/lifecycle checks. Overlapping Principal Point/Origin was reproduced with mouse events and fixed; direct origin/cancel/fine movement and hints were retested. Historical removed-feature tests are excluded; stale fixture/order/API assumptions were corrected and rerun. Graphical layouts inspected. Windows and Blender 5.2 only; no exhaustive real-world accuracy or cross-platform claim. Audit_Report.html and logs reside in the task workspace build/full_audit_01090.

## 0.10.92 usability controls

Verified new cube/plane/cylinder dimensions remain fixed at depths 6/12/24 and export successfully. Graphical tests verified a 440-pixel default sidebar, active scene preservation without extra scenes, workspace reuse and return navigation, marker lock/unlock actions and both notice states. Screenshots inspected for top-of-section warning/button order. Workspace template created and resaved by Blender; width preserved through library loading.

## 0.10.93 sidebar and marker notice

Verified exact 380px sidebar after Blender library save/reload, workspace reuse, scene preservation and marker lock/unlock. Inspected red locked-marker notice in a 1920x1080 Blender window.



0.10.94: Fixed Reconstruction canvas validation (Blender 5.2). Passed mixed landscape,
portrait, and same-aspect mixed-resolution matching; pixel-centre affine coordinates;
known and automatic lens synthetic solves; generated-camera reprojection against
matched marks; shared render size on timeline and manual camera switches; fixed
canvas on larger later imports; unchanged existing image pointers/marker coordinates;
source-file SHA-256 preservation; duplicate/flip lens-factor preservation; packed
save/reopen; marker/solve/create operator gating; real import/match operators; repeated
restricted registration; rendered pending/matched sidebar and portrait margins. All
15 existing solver unit tests passed. Tests use synthetic geometry and generated
images; no new claim of real-photo calibration accuracy.


0.10.95: All 15 solver regression tests and fixed-canvas Blender tests passed. Four
new unit tests cover disconnected/unshared-marker preflight, budget/deferred state,
and high-error stagnation versus low-error convergence. Blender tests cover previous
solution preservation, 120-second continuation requests, fingerprint invalidation,
reload cleanup and restricted registration. Graphical continuation UI was inspected.
The unchanged failing Purosangue automatic payload paused at 30.0 seconds versus
179.1 seconds in the earlier investigation; a five-second diagnostic continuation
retried a deferred group, skipping completed failed groups. No success or accuracy
claim is made for that failing real-image input.


0.10.103: Clean four-view fixtures with 8, 9, 10, 11 and 12 shared markers
passed with known and automatic lenses (10 cases). All 15 solver regression
tests passed. The partial-visibility regression now accepts either initializer,
since its 10-marker view can initialize globally; accuracy assertions are unchanged.
A bad fourth-view case retained three solved cameras and the requested metric scale.
Blender background verification passed for an eight-marker automatic solve and
projection through the generated cameras (less than 0.01 pixel error).


0.10.104: An isolated graphical Blender 5.2 session verified all twelve reference
fields using image-space hit testing. Locked marker coordinates and selection
were preserved. Empty clicks, Esc/right-click cancellation, the running-solver
poll guard, operator registration and actual invocation passed.


0.10.107: 22 tests passed (7 progressive scheduling/control tests and 15 solver
regressions). A clean first-stage result had identical cameras and points to
the existing 3 px algorithm. A noisy four-view fixture relaxed to 6 px and solved
all four cameras (8.16 px fit RMS). Blender tests verified solve/create, mode
selection, independent color changes, cache refresh and continuation validity.
Progressive and Custom sidebar layouts were rendered and visually inspected.


## 0.10.113 — floor-only orientation and marker-reference undo

Three-marker floors accept an absent or incomplete optional heading pair. The fallback uses the shortest proper rotation from the solved floor normal to the selected world normal. Axis-midpoint origin still requires both references. Existing explicit-axis behavior is preserved.

Blender 5.2 isolated checks passed: 36 floor-normal/heading/flip/partial-pair cases; parallel and antiparallel normals; collinear rejection; midpoint validation; unchanged explicit-axis results; all 12 marker selector targets; camera-space projection preservation. Native UI reproduction confirmed the old search-field X skipped the floor-method undo checkpoint. Search and clear now use undoable operators. Verified separate undo and redo of None -> Three Markers -> clear Axis Start, plus marker selection through the searchable popup. User projects were untouched.


## 0.10.114 — legacy calibration compatibility

Migrate pre-Progressive fingerprints only when the complete legacy calibration inputs match exactly. Restore projected floor links before checking the full orientation fingerprint. Edited marks, lenses and scale remain stale. Orientation errors preserve solved cameras and points, with a visible warning. Both synchronous and interactive result storage re-resolve linked floor guides from the newly solved calibration before applying orientation.

Isolated Blender verification on the reported Purosangue file: old 12-camera / 35-point geometry remains byte-for-byte equivalent; calibration colors and all floor links restored; migration idempotent. Fresh solve reaches 12 cameras at 0.9194577 px RMS and successfully applies linked floor orientation. Invalid linked markers preserve calibration and show a warning; repairing them clears that warning. Original blend untouched.


## 0.10.115 — source relinking and additive marker guidance

Relink Missing Images searches a selected folder recursively for original basenames, decodes candidates and checks original dimensions. Ambiguous or incompatible files remain unresolved with per-image messages. Packed canvases, marker coordinates and image IDs remain unchanged. Matching names/dimensions cannot establish content identity; the UI tells users to choose their original files. A source-path change updates otherwise-current fingerprints without validating stale edits.

Capture original calibration inputs at solve storage or before adding a marker. New marker observations retain existing quality colors and cameras; original input edits invalidate them. New markers remain unevaluated until a normal full solve. Selected-marker epipolar lines use retained calibrated cameras, clip to the image rectangle, and ignore disabled observations and degenerate camera baselines. No separate reference-point mode or diagnostic panel was added.

Validation: isolated Blender tests cover save/reopen, additive marking, full solving of a new marker, existing input invalidation, 36 synthetic epipolar correspondence checks, horizontal/vertical/degenerate lines, recursive source relinking, ambiguous filenames, dimension mismatch, packed-canvas pixel preservation, stale-result preservation, and register/unregister. Existing 22 solver/progressive regression tests pass. The user's open blend was not modified.


## 0.10.116 — camera reference opacity

Fine-Tuning has a project-wide Image Opacity slider (0–100%, default 65%, matching the previous camera background default). Changes update all generated reconstruction camera backgrounds immediately, including while transform adjustments are pending. New/recreated cameras inherit the setting. It does not affect image-editor opacity, geometry, calibration or unrelated cameras. Shared camera data is copied before editing.


## 0.10.117 — packed image availability

Missing-image detection recognizes a packed working image (original, fitted canvas or flipped copy) as available even when its external source path is absent. An unpacked image whose original file is missing still requires relinking, even if pixels remain cached in the running session. Verified with Blender image datablocks and save/reopen; no project paths, markers or calibration are changed by detection.


## 0.10.118 — Off-Cam marker overlay

Show Off-Cam Markers draws unplaced reconstructed markers as 15%-opacity hollow circles with overall marker quality colors. Outside-image projections use edge circles and directional chevrons; points behind the camera and disabled markers are omitted. Existing observations suppress ghosts, including disabled observations. It uses valid retained calibration, never creates observations, and does not imply visibility through occluding surfaces.


## 0.10.120 — ghost marker picking

Image marker-field eyedroppers and their hover labels now use the same projected screen positions as Off-Cam drawing, including inset edge circles. Placed marks have priority. Hidden ghosts, disabled points, behind-camera points and stale calibration remain unpickable. Picking assigns the existing marker name and never creates observations.


## 0.10.124 — marker defaults and magnifier display

Remove Independent Checkpoint from the user workflow; all enabled markers are submitted for camera fitting. Existing checkpoint flags are cleared on load/registration, and affected calibration requires a fresh solve. Legacy serialized fields and solver-format support remain readable. Remove the no-checkpoint warning and checkpoint-only UI indicators. New-project defaults: magnifier on, markers on, epipolar off, Off-Cam markers on. Explicit saved display preferences remain intact. The magnifier now converts scene-linear GPU image samples to display sRGB instead of displaying dark linear values directly.
