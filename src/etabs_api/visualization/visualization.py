"""
Public API facade for 3D visualization.

Wired into EtabsModel as self.visualization submodule.
Provides high-level export methods for users.
"""

from typing import Optional, Dict, Literal, Tuple
from pathlib import Path

from .geometry_extractor import GeometryExtractor
from .renderer_3d import Renderer3D


class Visualization:
    """
    Main visualization API for ETABS models.
    
    Wired into EtabsModel as etabs.visualization.
    
    Example:
        etabs = EtabsModel()
        # Export single perspective view
        etabs.visualization.export_3d_view(
            output_path='model_3d.png',
            view_mode='perspective',
            colors={'beam': (1, 0, 0)}  # Optional override
        )
        
        # Export both perspective and orthographic
        etabs.visualization.export_3d_view_both(
            output_dir='./visualizations/'
        )
    """
    
    def __init__(self, etabs_obj, sap_model):
        """
        Initialize visualization module.
        
        Args:
            etabs_obj: etabs_api.etabs_obj.EtabsModel instance
            sap_model: etabs.SapModel (COM interface)
        """
        self.etabs = etabs_obj
        self.SapModel = sap_model
        self.geometry_extractor = GeometryExtractor(sap_model, etabs_obj)
        self.renderer = Renderer3D()
    
    def export_3d_view(
        self,
        output_path: str,
        view_mode: Literal['perspective', 'orthographic'] = 'perspective',
        colors: Optional[Dict[str, Tuple[float, float, float]]] = None,
        dpi: int = 150,
    ):
        """
        Export 3D model view as single PNG/JPG image.
        
        Args:
            output_path: Path to output file (PNG/JPG)
            view_mode: 'perspective' (default) or 'orthographic'
            colors: Optional dict mapping object types to RGB tuples (0-1).
                   Keys: 'beam', 'column', 'brace', 'floor', 'wall', 'opening'
                   If None, uses defaults from GeometryExtractor.
            dpi: Resolution in DPI (default 150)
        
        Example:
            etabs.visualization.export_3d_view(
                'output.png',
                view_mode='perspective',
                colors={'beam': (1.0, 0.0, 0.0)},  # Red beams
                dpi=300
            )
        """
        # TODO: Implement export
        raise NotImplementedError("Phase 3 implementation pending")
    
    def export_3d_view_both(
        self,
        output_dir: str,
        colors: Optional[Dict[str, Tuple[float, float, float]]] = None,
        dpi: int = 150,
    ):
        """
        Export both perspective and orthographic views.
        
        Args:
            output_dir: Directory to save images
            colors: Optional color override (see export_3d_view)
            dpi: Resolution in DPI (default 150)
        
        Returns:
            dict with 'perspective' and 'orthographic' file paths
        
        Example:
            etabs.visualization.export_3d_view_both(
                output_dir='./3d_views/',
                dpi=300
            )
            # Creates: ./3d_views/model_perspective.png
            #          ./3d_views/model_orthographic.png
        """
        # TODO: Implement export
        raise NotImplementedError("Phase 3 implementation pending")
    
    def export_to_dxf_3d(self, output_path: str):
        """
        Export 3D geometry to DXF file (Phase 2 enhancement).
        
        Currently a placeholder for future implementation.
        """
        raise NotImplementedError("DXF 3D export planned for Phase 2")
