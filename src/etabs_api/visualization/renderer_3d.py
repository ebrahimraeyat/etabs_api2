"""
3D rendering engine for ETABS geometry using matplotlib.

Supports perspective and orthographic projection modes.
Outputs high-quality PNG/JPG images with white background.
"""

from typing import Optional, Literal
import matplotlib
matplotlib.use('Agg')  # Use non-interactive backend
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d import Axes3D
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
import numpy as np


class Renderer3D:
    """
    Renders ETABS 3D geometry using matplotlib.mplot3d.
    
    Features:
    - Perspective and orthographic projection modes
    - White background
    - Color-coded geometry (beams, columns, slabs, walls, etc.)
    - High-DPI PNG/JPG export
    
    Usage:
        renderer = Renderer3D()
        renderer.set_view_mode('perspective')
        fig = renderer.render_geometry(geometry_extractor)
        renderer.render_to_image(output_path='model.png', dpi=300)
    """
    
    def __init__(self, fig_width: float = 12, fig_height: float = 9, dpi: int = 100):
        """
        Initialize renderer.
        
        Args:
            fig_width: Figure width in inches
            fig_height: Figure height in inches
            dpi: DPI for rendering
        """
        self.fig_width = fig_width
        self.fig_height = fig_height
        self.dpi = dpi
        self.view_mode = 'perspective'  # or 'orthographic'
        self.fig = None
        self.ax = None
        self._drawn_types = set()  # Track drawn types for legend
        self._bounds_min = None  # Track data bounds for equal aspect ratio
        self._bounds_max = None
    
    def set_view_mode(self, mode: Literal['perspective', 'orthographic'] = 'perspective'):
        """
        Set the projection mode.
        
        Args:
            mode: 'perspective' (default) or 'orthographic'
        """
        if mode not in ('perspective', 'orthographic'):
            raise ValueError(f"Invalid view mode: {mode}. Use 'perspective' or 'orthographic'.")
        self.view_mode = mode
    
    def render_geometry(self, geometry_extractor) -> plt.Figure:
        """
        Render geometry from extractor into matplotlib figure.
        
        Args:
            geometry_extractor: GeometryExtractor instance with extract_all() method
        
        Returns:
            matplotlib.figure.Figure instance
        """
        # Reset drawn types and bounds for new render
        self._drawn_types = set()
        self._bounds_min = None
        self._bounds_max = None
        
        # Create figure with 3D axis
        self.fig = plt.figure(figsize=(self.fig_width, self.fig_height), dpi=self.dpi)
        self.ax = self.fig.add_subplot(111, projection='3d')
        
        # Set white background
        self.fig.patch.set_facecolor('white')
        self.ax.set_facecolor('white')
        
        # Extract geometry
        geometry = geometry_extractor.extract_all()
        
        # Draw frames and areas
        if geometry['frames']:
            self._draw_frames(geometry['frames'])
        if geometry['areas']:
            self._draw_areas(geometry['areas'])
        
        # Apply view projection
        self._apply_view_projection()
        
        # Set axis labels and limits
        self._configure_axes()
        
        return self.fig
    
    def render_to_image(self, output_path: str, dpi: Optional[int] = None):
        """
        Save rendered figure to image file.
        
        Args:
            output_path: Path to output PNG/JPG file
            dpi: DPI override (uses self.dpi if None)
        """
        if self.fig is None:
            raise ValueError("No figure rendered yet. Call render_geometry() first.")
        
        dpi_to_use = dpi or self.dpi
        self.fig.savefig(output_path, dpi=dpi_to_use, bbox_inches='tight', facecolor='white')
    
    def _draw_frames(self, frames):
        """Draw frame objects (beams/columns/braces) as 3D line segments or boxes."""
        for frame in frames:
            start = np.array(frame.start)
            end = np.array(frame.end)
            self._update_bounds(np.vstack([start, end]))
            
            # Draw as a line segment (simple representation)
            # For volumetric representation, we'd need to draw boxes around the line
            self.ax.plot(
                [start[0], end[0]],
                [start[1], end[1]],
                [start[2], end[2]],
                color=frame.color,
                linewidth=3,
            )
            
            self._drawn_types.add(frame.obj_type)
    
    def _draw_areas(self, areas):
        """Draw area objects (floors/walls/openings) as filled 3D polygons."""
        for area in areas:
            if len(area.vertices) < 3:
                continue  # Need at least 3 points for a polygon
            
            # Convert vertices to numpy array for easier manipulation
            vertices = np.array(area.vertices, dtype=float)
            self._update_bounds(vertices)
            
            # Poly3DCollection expects a list of polygons (lists of vertices)
            # Each vertex should be a tuple or array of (x, y, z)
            # Format: [polygon1, polygon2, ...] where each polygon is [[x1,y1,z1], [x2,y2,z2], ...]
            poly_list = [vertices.tolist()]
            
            collection = Poly3DCollection(
                poly_list,
                alpha=0.7,
                facecolor=area.color,
                edgecolor='black',
                linewidth=0.5,
            )
            self.ax.add_collection3d(collection)
            
            self._drawn_types.add(area.obj_type)
    
    def _apply_view_projection(self):
        """Apply perspective or orthographic projection."""
        if self.view_mode == 'perspective':
            self.ax.view_init(elev=20, azim=30)  # Isometric-like
        else:  # orthographic
            self.ax.view_init(elev=0, azim=0)  # Top-down orthographic
    
    def _update_bounds(self, points: np.ndarray):
        """Expand the tracked X/Y/Z bounds to include the given points."""
        pmin = points.min(axis=0)
        pmax = points.max(axis=0)
        if self._bounds_min is None:
            self._bounds_min, self._bounds_max = pmin, pmax
        else:
            self._bounds_min = np.minimum(self._bounds_min, pmin)
            self._bounds_max = np.maximum(self._bounds_max, pmax)
    
    def _configure_axes(self):
        """Hide axes/ticks/panes and enforce equal X/Y/Z scale so the model isn't distorted."""
        self.ax.set_axis_off()
        
        if self._bounds_min is not None:
            extents = self._bounds_max - self._bounds_min
            # Avoid a zero-size axis (e.g. perfectly flat/degenerate model)
            extents = np.where(extents > 0, extents, 1.0)
            self.ax.set_box_aspect(tuple(extents.tolist()))  # equal real-world X/Y/Z proportions
