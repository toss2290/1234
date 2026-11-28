"""User-facing explanations of the checks that rejected lens initialization."""
import textwrap


def dialog_lines(message, width=68):
    return [line for paragraph in message.splitlines()
            for line in (textwrap.wrap(paragraph, width=width) or [''])]


def lens_overlap_failure(images, points, observations, failed, reports=None, threshold=None):
    fitting = {iid: {pid for image_id, pid in observations
                    if image_id == iid and pid in points
                    and not points[pid].get('checkpoint', False)} for iid in images}
    labels = {iid: images[iid].get('diagnostic_label', images[iid].get('name', str(iid)))
              for iid in images}
    lines = ['Could not complete automatic lens initialization.']
    if threshold is not None:
        lines.append(f'Checks below used a {threshold:g}-pixel tolerance.')
    for iid in failed:
        best = max((len(fitting[iid] & marks) for other, marks in fitting.items()
                    if other != iid), default=0)
        if best < 8:
            lines.append(f'{labels[iid]}: at most {best} shared markers with one other image; below the 8-marker initialization threshold.')
    for report in reports or []:
        a, b = report['pair']
        if not any(i in failed for i in (a, b)) or report['reason'] == 'count':
            continue
        pair = f'{labels[a]} + {labels[b]}'
        if report['reason'] == 'planar':
            lines.append(f'{pair}: {report["inliers"]} of {report["shared"]} matches fit a flat-plane transformation; lens estimation is ambiguous.')
        elif report['reason'] == 'fundamental':
            lines.append(f'{pair}: only {report["inliers"]} of {report["shared"]} shared markers passed the geometry check; 8 are required.')
            if report.get('rejected'):
                lines.append('Check ' + ', '.join(report['rejected']) + ' in both images. These were inconsistent with the estimated geometry, not necessarily incorrect placements.')
        else:
            lines.append(f'{pair}: a stable camera-geometry estimate could not be calculated from {report["shared"]} shared markers.')
    if not reports and any(max((len(fitting[i] & fitting[j]) for j in images if i != j), default=0) >= 8 for i in failed):
        lines.append('Shared-marker counts were sufficient for some pairs, but their geometry checks failed.')
    lines += ['', 'Next steps:',
              'Check the listed matches and use points across different surfaces and depths.',
              'Or establish another starting pair with at least 8 accurately shared markers and usable depth. Add an intermediate view if needed.',
              'Eight matches are a minimum for initialization, not a guarantee. Remaining views must also connect to the reconstruction.']
    return '\n'.join(lines)
