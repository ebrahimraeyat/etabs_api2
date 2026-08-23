from pathlib import Path
import os
import sys
import math
import zipfile
from typing import Iterable, Union

import pandas as pd
import numpy as np

def flatten_list(nested_list):
    return [item for sublist in nested_list for item in (flatten_list(sublist) if isinstance(sublist, list) else [sublist])]

def flatten_set(nested_set):
    return {element for subset in nested_set for element in (flatten_set(subset) if isinstance(subset, set) else {subset})}

def is_text_in_list_elements(
        text_list: list,
        partial_text: str,
        ):
    matching_elements = [text for text in text_list if partial_text in text]
    return len(matching_elements) > 0


def get_exe_path(program_name):
    import subprocess
    try:
        result = subprocess.check_output(['where', program_name], shell=True, text=True)
        return result.strip()
    except subprocess.CalledProcessError:
        return None
    
def get_temp_filepath(suffix='EDB', filename='test', random=False) -> Path:
    import tempfile
    if random:
        return Path(tempfile.NamedTemporaryFile(suffix=f".{suffix}", delete=True).name)
    temp_path = Path(tempfile.gettempdir())
    temp_file_path = temp_path / f"{filename}.{suffix}"
    return temp_file_path


def zip_files(
    filenames: Union[str, Path, Iterable[Union[str, Path]], None]=None,
        etabs=None,
        prefix: str='',
        suffix: str='',
        output_path: Union[str, Path, None]=None,
        preserve_structure: bool=True,
        ) -> Path:
    '''
    Zip selected files.

    Relative filenames are resolved from the current ETABS model folder when etabs is provided.
    When preserve_structure is True (default), each file keeps its subfolder path (relative to
    the common parent of all selected files) inside the archive; when False, every file is
    stored flat at the root of the archive.
    '''
    if filenames is None:
        raise ValueError('filenames must be provided.')
    if isinstance(filenames, (str, Path)):
        filenames = [filenames]

    model_path = None
    base_folder = None
    if etabs is not None:
        model_filename = etabs.SapModel.GetModelFilename()
        if not model_filename:
            raise ValueError('ETABS model file path is empty.')
        model_path = Path(model_filename)
        base_folder = model_path.parent

    selected_files = []
    for filename in filenames:
        file_path = Path(filename)
        if not file_path.is_absolute() and base_folder is not None:
            file_path = base_folder / file_path
        if not file_path.is_file():
            raise FileNotFoundError(f'File does not exist: {file_path}')
        selected_files.append(file_path)

    if not selected_files:
        raise ValueError('filenames must include at least one file.')

    if output_path is None:
        archive_stem = model_path.stem if model_path is not None else selected_files[0].parent.name
        output_file = selected_files[0].parent / f'{prefix}{archive_stem}{suffix}.zip'
    else:
        output_file = Path(output_path)
        if output_file.suffix.lower() != '.zip':
            output_file = output_file.with_suffix('.zip')
    output_file.parent.mkdir(parents=True, exist_ok=True)

    common_base = None
    if preserve_structure:
        resolved = [f.resolve() for f in selected_files]
        if len(resolved) == 1:
            common_base = resolved[0].parent
        else:
            try:
                common_base = Path(os.path.commonpath([str(f) for f in resolved]))
            except ValueError:
                common_base = None

    with zipfile.ZipFile(output_file, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for file_path in selected_files:
            if file_path.resolve() == output_file.resolve():
                continue
            if common_base is not None:
                try:
                    arcname = file_path.resolve().relative_to(common_base)
                except ValueError:
                    arcname = file_path.name
            else:
                arcname = file_path.name
            archive.write(file_path, arcname)

    return output_file

def open_file(filename):
    if sys.platform == "win32":
        os.startfile(filename)
    else:
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.call([opener, filename])

def change_unit(force=None, length=None):
    def decorator(original_method):
        def wrapper(self, *args, **kwargs):
            # Get the unit from etabs
            curr_force, curr_length = self.etabs.get_current_unit()
            print(f"{curr_force=}, {curr_length=}")
            force_to_use = force if force is not None else curr_force
            length_to_use = length if length is not None else curr_length
            print(f"{force_to_use=}, {length_to_use=}")
            self.etabs.set_current_unit(force_to_use, length_to_use)

            # Call the original method
            result = original_method(self, *args, **kwargs)

            # Set the unit back in etabs
            self.etabs.set_current_unit(curr_force, curr_length)

            return result

        return wrapper
    return decorator

def print_arguments(original_method):
    def wrapper(*args, **kwargs):
        # print arguments
        for i in args:
            print(f"{i}")
        for key, value in kwargs.items():
            print(f"{key}= {value}")
        # Call the original method
        result = original_method(*args, **kwargs)
        return result
    return wrapper

def has_attribs(
        obj,
        attribs: list,
        function=any   # all
        ):
    return function(hasattr(obj, attr) for attr in attribs)

def get_unique_load_combinations(
        data: list,
        sequence_numbering: bool=False,
        prefix : str = 'COMBO',
        suffix : str = '',
        ):
    '''
    it gives a list contain load combinations and return the unique load combinations
    '''
    combos = {}
    for i in range(0, len(data) - 3, 4):
        name = data[i]
        lc = data[i+2]
        sf = data[i+3]
        content = combos.get(name, None)
        if content is None:
            combos[name] = f"{lc} {sf}"
        else:
            combos[name] += f" {lc} {sf}"
    un_combos = {}
    un_combo_list = []
    j = 1
    for comb, content in combos.items():
        name = un_combos.get(content, None)
        if name is None:
            un_combos[content] = comb
            split_content = content.split(" ")
            if sequence_numbering:
                comb = f"{prefix}{j}{suffix}"
                j += 1
            for i in range(0, len(split_content) - 1, 2):
                lc = split_content[i]
                sf = float(split_content[i+1])
                un_combo_list.extend([comb, "Linear Add", lc, sf])
    return un_combo_list

def filter_and_sort(elements):
    """
    Filters and sorts a list of floats and bounding ranges.

    Parameters:
    elements (list): A list containing floats and bounding ranges (tuples of two floats).

    Returns:
    list: A sorted list of floats and bounding ranges, with floats within any bounding range removed.
    """
    elements = set(elements)
    floats = []
    bounds = []
    
    # Separate floats and bounds
    for elem in elements:
        if isinstance(elem, (tuple, list)) and len(elem) == 2:
            bounds.append(elem)
        else:
            floats.append(elem)
    # Combine overlapping bounds
    combined_bounds = []
    for b in sorted(bounds, key=lambda x: x[0]):
        if not combined_bounds or combined_bounds[-1][1] < b[0]:
            combined_bounds.append(b)
        else:
            combined_bounds[-1] = (combined_bounds[-1][0], max(combined_bounds[-1][1], b[1]))

    # Filter out floats that are within any bounding range
    filtered_floats = []
    for f in floats:
        if not any(b[0] <= f <= b[1] for b in combined_bounds):
            filtered_floats.append(f)

    # Combine filtered floats and combined bounds
    combined_list = filtered_floats + combined_bounds
    sorted_combined = sorted(combined_list, key=lambda x: x[0] if isinstance(x, (list, tuple)) else x)
    return sorted_combined

def find_roots(x,y):
    s = np.abs(np.diff(np.sign(y))).astype(bool)
    z = x[:-1][s] + np.diff(x)[s]/(np.abs(y[1:][s]/y[:-1][s])+1)
    return z

def get_sign_of_value(value, tol=.001):
    if math.isclose(value, 0, abs_tol=tol):
        return '0'
    elif value > 0:
        return '+'
    else:
        return '-'
    
def rectangle_vertexes(
                       bx,
                       by,
                       center=(0, 0),
                       ):
    dx = bx / 2
    dy = by / 2
    v1 = (center[0] - dx, center[1] - dy)
    v2 = (center[0] + dx, center[1] - dy)
    v3 = (center[0] + dx, center[1] + dy)
    v4 = (center[0] - dx, center[1] + dy)
    return [v1, v2, v3, v4, v1]

def rebar_centers(
    width: float,
    height: float,
    N: int,
    M: int,
    corner_diameter: int,
    longitudinal_diameter: int,
    tie_diameter: int = 10,
    cover: int = 40,
    center=(0, 0),
):
    corners = []
    longitudinals = []
    c = cover + tie_diameter + corner_diameter / 2
    # c1 = cover + tie_diameter + longitudinal_diameter / 2
    b = width - 2 * (cover + tie_diameter) - corner_diameter
    dx = b / (N - 1)
    h = height - 2 * (cover + tie_diameter) - corner_diameter
    dy = h / (M - 1)
    x1 = -width / 2 + c
    y1 = -height / 2 + c
    x2 = width / 2 - c
    y2 = height / 2 - c
    for i in range(N):
        for j in range(M):
            if i in (0, N -1) and j in (0, M - 1):
                x = -width / 2 + (c + i * dx)
                y = -height / 2 + (c + j * dy)
                corners.append((x + center[0], y + center[1]))
                continue
            x = -width / 2 + (c + i * dx)
            y = -height / 2 + (c + j * dy)
            if x1 + 1 < x < x2 - 1 and y1 + 1 < y < y2 - 1:
                continue
            epsilon = (corner_diameter - longitudinal_diameter) / 2
            if i == 0:
                x -= epsilon
            if i == N - 1:
                x += epsilon
            if j == 0:
                y -= epsilon
            if j == M - 1:
                y += epsilon
            longitudinals.append((x + center[0], y + center[1]))
    return corners, longitudinals

def get_column_labels(df, etabs):
    '''
    Get labels for each column in the DataFrame.
    This function iterates through each column in the DataFrame, retrieves the names of the columns,
    and then uses the ETABS API to get the label for each name.
    It returns a list of labels corresponding to each column in the DataFrame.
    :param df: DataFrame containing column names.
    :param etabs: ETABS API object.
    '''
    def labels_for_column(col):
        labels = set()
        for name in col.dropna():
            if name is not None and name != '':
                label = etabs.SapModel.FrameObj.GetLabelFromName(str(name))[0]
                if label is not None:
                    labels.add(label)
        return ','.join(sorted(labels))
    raw_labels = [labels_for_column(df[c]) for c in df.columns]
    # De-duplicate (e.g. empty/all-None stacks) so column labels stay unique —
    # duplicate labels break scalar `.at[]`/`.loc[]` lookups (returns a Series).
    seen: dict = {}
    unique_labels = []
    for i, label in enumerate(raw_labels):
        key = label if label else f"Stack{i + 1}"
        count = seen.get(key, 0)
        seen[key] = count + 1
        unique_labels.append(key if count == 0 else f"{key}_{count + 1}")
    return unique_labels

def broadcast(x, n):
    # if scalar, repeat; if list-like, ensure length matches n
    if not isinstance(x, (list, tuple, pd.Series)):
        x = [x] * n
    return x