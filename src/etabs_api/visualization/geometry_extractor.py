"""
Geometry extraction from ETABS models using COM API.

Uses batch processing patterns from import_model.py for efficient data retrieval.
Outputs structured geometry objects (frames + areas) with RGB colors.
"""

from typing import Dict, List, Tuple, Optional


class Box3D:
    """Represents a 3D rectangular box (beam/column)."""
    
    def __init__(
        self,
        name: str,
        obj_type: str,  # 'beam', 'column', 'brace'
        story: str,
        start: Tuple[float, float, float],
        end: Tuple[float, float, float],
        width: float,
        height: float,
        rotation: float,
        color: Tuple[float, float, float],
        local2: Optional[Tuple[float, float, float]] = None,
        local3: Optional[Tuple[float, float, float]] = None,
    ):
        self.name = name
        self.obj_type = obj_type
        self.story = story
        self.start = start
        self.end = end
        self.width = width
        self.height = height
        self.rotation = rotation
        self.color = color  # RGB (0-1)
        # Real cross-section orientation (direction cosines of local axes 2/3).
        # None means the renderer falls back to a default orientation.
        self.local2 = local2
        self.local3 = local3


class Polygon3D:
    """Represents a 3D polygon (floor/wall/opening)."""
    
    def __init__(
        self,
        name: str,
        obj_type: str,  # 'floor', 'wall', 'opening'
        story: str,
        vertices: List[Tuple[float, float, float]],
        color: Tuple[float, float, float],
    ):
        self.name = name
        self.obj_type = obj_type
        self.story = story
        self.vertices = vertices  # List of (x, y, z) tuples in order
        self.color = color  # RGB (0-1)


class GeometryExtractor:
    """
    Extracts 3D geometry from ETABS models using COM API batch processing.
    
    Leverages patterns from import_model.py for efficient retrieval:
    - Batch API calls (GetAllFrames, GetAllAreas)
    - Delimiter-based polygon extraction
    - RGB color tuples (0-1 range) for matplotlib compatibility
    
    Usage:
        extractor = GeometryExtractor(etabs.SapModel, etabs)
        geometry = extractor.extract_all(colors={'beam': (1,0,0), ...})
    """
    
    # Default RGB colors (0-1 range)
    DEFAULT_COLORS = {
        'beam': (1.0, 1.0, 0.0),         # Yellow
        'column': (0.0, 0.6, 0.0),       # Green
        'brace': (1.0, 1.0, 0.0),        # Yellow
        'wall': (1.0, 0.0, 0.0),         # Red
        'floor': (0.80, 0.80, 0.80),     # Gray
        'slab': (0.80, 0.80, 0.80),      # Gray
        'opening': (1.0, 0.33, 1.0),     # Magenta
    }
    
    def __init__(self, sap_model, etabs_obj):
        """
        Initialize geometry extractor.
        
        Args:
            sap_model: etabs.SapModel (COM interface)
            etabs_obj: etabs_api.etabs_obj.EtabsModel instance
        """
        self.SapModel = sap_model
        self.etabs = etabs_obj
    
    def extract_all(self, colors: Optional[Dict[str, Tuple[float, float, float]]] = None) -> Dict:
        """
        Extract all geometry from ETABS model.
        
        Args:
            colors: Optional color override dict, keyed by object type.
                   If None, uses DEFAULT_COLORS.
        
        Returns:
            dict with 'frames' and 'areas' lists containing geometry objects.
        """
        # Use provided colors or defaults
        color_map = self.DEFAULT_COLORS.copy()
        if colors:
            color_map.update(colors)
        
        frames = self._extract_frames(color_map)
        areas = self._extract_areas(color_map)
        
        return {
            'frames': frames,
            'areas': areas,
        }
    
    def _extract_frames(self, color_map: Dict) -> List[Box3D]:
        """
        Extract frame objects (beams, columns, braces) using GetAllFrames.
        
        Implements batch processing pattern from import_model.py.
        Returns batch-retrieved frame properties and coordinates.
        """
        frames_list = []
        
        # GetAllFrames returns tuple:
        # (count, names[], section_names[], story_names[], point1_names[], point2_names[],
        #  x1[], y1[], z1[], x2[], y2[], z2[], angle[], ...)
        frame_data = self.SapModel.FrameObj.GetAllFrames()
        frame_count = frame_data[0]
        
        if frame_count == 0:
            return frames_list
        
        frame_names = frame_data[1]
        section_names = frame_data[2]
        
        # Coordinate indices in the tuple: [6:9] = start, [9:12] = end
        x1_coords = frame_data[6]
        y1_coords = frame_data[7]
        z1_coords = frame_data[8]
        x2_coords = frame_data[9]
        y2_coords = frame_data[10]
        z2_coords = frame_data[11]
        
        # Real cross-section dimensions come from PropFrame.GetAllFrameProperties,
        # keyed by section name: index 3 = T3 (depth/height), index 4 = T2 (width).
        section_dims: Dict[str, Tuple[float, float]] = {}
        frame_props = self.SapModel.PropFrame.GetAllFrameProperties()
        if frame_props[0] > 0:
            for name, t3, t2 in zip(frame_props[1], frame_props[3], frame_props[4]):
                section_dims[name] = (t2, t3)  # (width, height)
        
        for i in range(frame_count):
            frame_name = frame_names[i]
            section_name = section_names[i]
            
            # Get coordinates
            start = (x1_coords[i], y1_coords[i], z1_coords[i])
            end = (x2_coords[i], y2_coords[i], z2_coords[i])
            
            # Get dimensions
            width, height = section_dims.get(section_name, (0.3, 0.3))
            
            # Get real cross-section orientation (local axes 2/3 as global direction cosines)
            try:
                matrix = self.SapModel.FrameObj.GetTransformationMatrix(frame_name, True)[0]
                local2 = (matrix[3], matrix[4], matrix[5])
                local3 = (matrix[6], matrix[7], matrix[8])
                rotation = 0.0
            except Exception:
                local2 = local3 = None
                rotation = 0.0
            
            # Get story label
            try:
                label, story, _ = self.SapModel.FrameObj.GetLabelFromName(frame_name)
            except:
                label = frame_name
                story = "Unknown"
            
            # Classify frame type and get color
            obj_type = 'beam'  # default
            if self.etabs.frame_obj.is_column(frame_name):
                obj_type = 'column'
            elif self.etabs.frame_obj.is_brace(frame_name):
                obj_type = 'brace'
            
            color = color_map.get(obj_type, self.DEFAULT_COLORS[obj_type])
            
            # Create Box3D object
            box = Box3D(
                name=frame_name,
                obj_type=obj_type,
                story=story,
                start=start,
                end=end,
                width=width,
                height=height,
                rotation=rotation,
                color=color,
                local2=local2,
                local3=local3,
            )
            frames_list.append(box)
        
        return frames_list
    
    def _extract_areas(self, color_map: Dict) -> List[Polygon3D]:
        """
        Extract area objects (floors, walls, openings) using GetAllAreas.
        
        Uses delimiter-based polygon extraction from flattened coordinate arrays.
        Implementation based on import_model.py pattern.
        """
        areas_list = []
        
        # GetAllAreas returns tuple:
        # (count, names[], design_types[], _, delimiters[], _, 
        #  x_coords[], y_coords[], z_coords[], ...)
        area_data = self.SapModel.AreaObj.GetAllAreas()
        area_count = area_data[0]
        
        if area_count == 0:
            return areas_list
        
        area_names = area_data[1]
        design_types = area_data[2]
        delimiters = area_data[4]
        
        # Flattened coordinate arrays
        x_coords = area_data[6]
        y_coords = area_data[7]
        z_coords = area_data[8]
        
        # Extract polygons using delimiters
        start_idx = 0
        for i in range(area_count):
            area_name = area_names[i]
            design_type = design_types[i]
            end_idx = delimiters[i] + 1  # delimiters point to last index of polygon
            
            # Extract vertices for this polygon
            xs = x_coords[start_idx:end_idx]
            ys = y_coords[start_idx:end_idx]
            zs = z_coords[start_idx:end_idx]
            
            vertices = list(zip(xs, ys, zs))
            
            # Map design type to object type
            obj_type = 'floor'  # default
            if design_type == 1:
                obj_type = 'wall'
            elif design_type == 4:
                obj_type = 'opening'
            elif design_type == 2:
                obj_type = 'floor'
            
            # Get story label
            try:
                label, story, _ = self.SapModel.AreaObj.GetLabelFromName(area_name)
            except:
                label = area_name
                story = "Unknown"
            
            color = color_map.get(obj_type, self.DEFAULT_COLORS[obj_type])
            
            # Create Polygon3D object
            polygon = Polygon3D(
                name=area_name,
                obj_type=obj_type,
                story=story,
                vertices=vertices,
                color=color,
            )
            areas_list.append(polygon)
            
            start_idx = end_idx
        
        return areas_list
