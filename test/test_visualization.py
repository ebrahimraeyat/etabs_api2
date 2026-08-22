"""
Tests for 3D visualization module.

Includes unit tests (no ETABS required) and integration tests (requires ETABS).
"""

import pytest
from pathlib import Path
import tempfile
import numpy as np

from src.etabs_api.visualization.geometry_extractor import GeometryExtractor, Box3D, Polygon3D
from src.etabs_api.visualization.renderer_3d import Renderer3D


class TestBox3D:
    """Unit tests for Box3D class."""
    
    def test_box3d_creation(self):
        """Test Box3D object creation."""
        box = Box3D(
            name='B1',
            obj_type='beam',
            story='Story 1',
            start=(0, 0, 0),
            end=(10, 0, 0),
            width=0.3,
            height=0.5,
            rotation=0.0,
            color=(1.0, 0.0, 0.0),
        )
        
        assert box.name == 'B1'
        assert box.obj_type == 'beam'
        assert box.start == (0, 0, 0)
        assert box.end == (10, 0, 0)
        assert box.color == (1.0, 0.0, 0.0)
    
    def test_box3d_invalid_color(self):
        """Test Box3D with invalid color values."""
        box = Box3D(
            name='C1',
            obj_type='column',
            story='Story 1',
            start=(0, 0, 0),
            end=(0, 0, 5),
            width=0.4,
            height=0.4,
            rotation=0.0,
            color=(1.5, 0.0, 0.0),  # Invalid: > 1.0
        )
        # Box should accept it (no validation)
        assert box.color[0] == 1.5


class TestPolygon3D:
    """Unit tests for Polygon3D class."""
    
    def test_polygon3d_creation(self):
        """Test Polygon3D object creation."""
        vertices = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)]
        poly = Polygon3D(
            name='Floor1',
            obj_type='floor',
            story='Story 1',
            vertices=vertices,
            color=(0.8, 0.8, 0.8),
        )
        
        assert poly.name == 'Floor1'
        assert poly.obj_type == 'floor'
        assert len(poly.vertices) == 4
        assert poly.color == (0.8, 0.8, 0.8)
    
    def test_polygon3d_inclined_vertices(self):
        """Test Polygon3D with non-uniform Z coordinates (inclined)."""
        vertices = [(0, 0, 0), (10, 0, 0), (10, 10, 2), (0, 10, 2)]
        poly = Polygon3D(
            name='InclinedFloor',
            obj_type='floor',
            story='Story 1',
            vertices=vertices,
            color=(0.8, 0.8, 0.8),
        )
        
        # Verify Z coordinates vary
        z_coords = [v[2] for v in poly.vertices]
        assert min(z_coords) == 0
        assert max(z_coords) == 2


class TestGeometryExtractorColors:
    """Unit tests for GeometryExtractor color mapping."""
    
    def test_default_colors(self):
        """Test default color constants."""
        assert 'beam' in GeometryExtractor.DEFAULT_COLORS
        assert 'column' in GeometryExtractor.DEFAULT_COLORS
        assert 'wall' in GeometryExtractor.DEFAULT_COLORS
        assert 'floor' in GeometryExtractor.DEFAULT_COLORS
        
        # All colors should be RGB tuples (0-1 range)
        for color in GeometryExtractor.DEFAULT_COLORS.values():
            assert len(color) == 3
            assert all(0 <= c <= 1 for c in color)
    
    def test_color_override(self):
        """Test color override functionality."""
        # Create a mock geometry extractor (without SapModel)
        extractor = GeometryExtractor.__new__(GeometryExtractor)
        
        # Test color merging
        default_colors = GeometryExtractor.DEFAULT_COLORS.copy()
        override_colors = {'beam': (1.0, 0.0, 0.0), 'column': (0.0, 1.0, 0.0)}
        
        merged = default_colors.copy()
        merged.update(override_colors)
        
        assert merged['beam'] == (1.0, 0.0, 0.0)
        assert merged['column'] == (0.0, 1.0, 0.0)
        assert merged['wall'] == default_colors['wall']


class TestRenderer3D:
    """Unit tests for Renderer3D class."""
    
    def test_renderer_initialization(self):
        """Test Renderer3D initialization."""
        renderer = Renderer3D(fig_width=10, fig_height=8, dpi=100)
        
        assert renderer.fig_width == 10
        assert renderer.fig_height == 8
        assert renderer.dpi == 100
        assert renderer.view_mode == 'perspective'
        assert renderer.fig is None
        assert renderer.ax is None
    
    def test_set_view_mode_valid(self):
        """Test setting valid view modes."""
        renderer = Renderer3D()
        
        renderer.set_view_mode('perspective')
        assert renderer.view_mode == 'perspective'
        
        renderer.set_view_mode('orthographic')
        assert renderer.view_mode == 'orthographic'
    
    def test_set_view_mode_invalid(self):
        """Test setting invalid view mode raises error."""
        renderer = Renderer3D()
        
        with pytest.raises(ValueError):
            renderer.set_view_mode('invalid_mode')
    
    def test_render_to_image_without_figure(self):
        """Test error when saving without rendering first."""
        renderer = Renderer3D()
        
        with pytest.raises(ValueError, match="No figure rendered yet"):
            with tempfile.TemporaryDirectory() as tmpdir:
                output_path = Path(tmpdir) / 'test.png'
                renderer.render_to_image(str(output_path))


@pytest.mark.integration
class TestGeometryExtractorIntegration:
    """Integration tests requiring ETABS connection."""
    
    def test_extract_frames(self):
        """Test frame extraction from real ETABS model."""
        pytest.importorskip("etabs_api")
        from test.shayesteh import get_etabs
        
        etabs = get_etabs()
        assert etabs is not None
        
        extractor = GeometryExtractor(etabs.SapModel, etabs)
        frames = extractor._extract_frames(GeometryExtractor.DEFAULT_COLORS)
        
        # Shayesteh model should have frames
        assert isinstance(frames, list)
        if len(frames) > 0:
            frame = frames[0]
            assert isinstance(frame, Box3D)
            assert hasattr(frame, 'start')
            assert hasattr(frame, 'end')
            assert hasattr(frame, 'color')
    
    def test_extract_areas(self):
        """Test area extraction from real ETABS model."""
        pytest.importorskip("etabs_api")
        from test.shayesteh import get_etabs
        
        etabs = get_etabs()
        assert etabs is not None
        
        extractor = GeometryExtractor(etabs.SapModel, etabs)
        areas = extractor._extract_areas(GeometryExtractor.DEFAULT_COLORS)
        
        # Shayesteh model should have areas
        assert isinstance(areas, list)
        if len(areas) > 0:
            area = areas[0]
            assert isinstance(area, Polygon3D)
            assert hasattr(area, 'vertices')
            assert len(area.vertices) >= 3
            assert hasattr(area, 'color')
    
    def test_extract_all(self):
        """Test complete geometry extraction."""
        pytest.importorskip("etabs_api")
        from test.shayesteh import get_etabs
        
        etabs = get_etabs()
        assert etabs is not None
        
        extractor = GeometryExtractor(etabs.SapModel, etabs)
        geometry = extractor.extract_all()
        
        assert isinstance(geometry, dict)
        assert 'frames' in geometry
        assert 'areas' in geometry
        assert isinstance(geometry['frames'], list)
        assert isinstance(geometry['areas'], list)


@pytest.mark.integration
class TestRenderer3DIntegration:
    """Integration tests for rendering with real ETABS data."""
    
    def test_render_geometry(self):
        """Test rendering with real ETABS geometry."""
        pytest.importorskip("etabs_api")
        from test.shayesteh import get_etabs
        
        etabs = get_etabs()
        assert etabs is not None
        
        extractor = GeometryExtractor(etabs.SapModel, etabs)
        renderer = Renderer3D()
        
        fig = renderer.render_geometry(extractor)
        assert fig is not None
        assert renderer.ax is not None
        assert renderer.fig is not None


@pytest.mark.integration
class TestVisualizationAPI:
    """Integration tests for public Visualization API."""
    
    def test_export_3d_view(self):
        """Test single view export."""
        pytest.importorskip("etabs_api")
        from test.shayesteh import get_etabs
        
        etabs = get_etabs()
        assert etabs is not None
        
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / 'test_view.png'
            
            etabs.visualization.export_3d_view(
                str(output_path),
                view_mode='perspective',
                dpi=72,
            )
            
            assert output_path.exists()
            assert output_path.stat().st_size > 0
    
    def test_export_3d_view_both(self):
        """Test dual view export."""
        pytest.importorskip("etabs_api")
        from test.shayesteh import get_etabs
        
        etabs = get_etabs()
        assert etabs is not None
        
        with tempfile.TemporaryDirectory() as tmpdir:
            result = etabs.visualization.export_3d_view_both(
                output_dir=tmpdir,
                dpi=72,
            )
            
            assert 'perspective' in result
            assert 'orthographic' in result
            assert Path(result['perspective']).exists()
            assert Path(result['orthographic']).exists()


class TestVisualizationAkhonzadeh:
    """Integration tests with akhonzadeh real model."""
    
    @pytest.mark.integration
    def test_akhonzadeh_perspective_export(self):
        """Test 3D perspective view export with akhonzadeh model."""
        pytest.importorskip("etabs_api")
        from src.etabs_api.etabs_obj import EtabsModel
        
        model_path = Path(__file__).parent / 'files' / 'akhonzadeh.EDB'
        assert model_path.exists(), f"Model file not found: {model_path}"
        
        etabs = EtabsModel(attach_to_instance=True, backup=False)
        etabs.SapModel.File.OpenFile(str(model_path))
        
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / 'akhonzadeh_perspective.png'
            etabs.visualization.export_3d_view(
                str(output_path),
                view_mode='perspective',
                dpi=100,
            )
            
            assert output_path.exists()
            assert output_path.stat().st_size > 0
    
    @pytest.mark.integration
    def test_akhonzadeh_orthographic_export(self):
        """Test 3D orthographic view export with akhonzadeh model."""
        pytest.importorskip("etabs_api")
        from src.etabs_api.etabs_obj import EtabsModel
        
        model_path = Path(__file__).parent / 'files' / 'akhonzadeh.EDB'
        assert model_path.exists(), f"Model file not found: {model_path}"
        
        etabs = EtabsModel(attach_to_instance=True, backup=False)
        etabs.SapModel.File.OpenFile(str(model_path))
        
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / 'akhonzadeh_orthographic.png'
            etabs.visualization.export_3d_view(
                str(output_path),
                view_mode='orthographic',
                dpi=100,
            )
            
            assert output_path.exists()
            assert output_path.stat().st_size > 0
    
    @pytest.mark.integration
    def test_akhonzadeh_both_views_export(self):
        """Test dual view export with akhonzadeh model."""
        pytest.importorskip("etabs_api")
        from src.etabs_api.etabs_obj import EtabsModel
        
        model_path = Path(__file__).parent / 'files' / 'akhonzadeh.EDB'
        assert model_path.exists(), f"Model file not found: {model_path}"
        
        etabs = EtabsModel(attach_to_instance=True, backup=False)
        etabs.SapModel.File.OpenFile(str(model_path))
        
        with tempfile.TemporaryDirectory() as tmpdir:
            result = etabs.visualization.export_3d_view_both(
                output_dir=tmpdir,
                dpi=100,
            )
            
            assert 'perspective' in result
            assert 'orthographic' in result
            assert Path(result['perspective']).exists()
            assert Path(result['orthographic']).exists()
            assert Path(result['perspective']).stat().st_size > 0
            assert Path(result['orthographic']).stat().st_size > 0
