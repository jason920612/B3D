"""Blender startup module for the B3D native road generator."""

import ctypes as ct
from pathlib import Path

import bpy
from bpy.props import FloatProperty, IntProperty


def _geometry(width, length, segments, bend):
    library = ct.CDLL(str(Path(bpy.app.binary_path).with_name("b3d_road.dll")))
    generate = library.b3d_road_v1
    number, index = ct.c_double, ct.c_uint32
    generate.argtypes = [number, number, index, number, ct.POINTER(number), index,
                         ct.POINTER(index), index, ct.POINTER(number)]
    generate.restype = ct.c_int
    xyz = (number * (6 * (segments + 1)))()
    quads = (index * (4 * segments))()
    gain = number()
    status = generate(width, length, segments, bend, xyz, len(xyz), quads, len(quads),
                      ct.byref(gain))
    if status:
        raise ValueError(f"Native road geometry rejected the input (status {status})")
    vertices = [xyz[i:i + 3] for i in range(0, len(xyz), 3)]
    faces = [quads[i:i + 4] for i in range(0, len(quads), 4)]
    return vertices, faces, gain.value


class MESH_OT_b3d_road(bpy.types.Operator):
    """Generate a road along world Y using the local native geometry module"""

    bl_idname = "mesh.b3d_road"
    bl_label = "B3D Road"
    bl_options = {'REGISTER', 'UNDO'}

    width: FloatProperty(name="Width", default=6.0, min=0.001, max=100000.0)
    length: FloatProperty(name="Length", default=10.0, min=0.001, max=100000.0)
    segments: IntProperty(name="Segments", default=4, min=1, max=65536)
    bend: FloatProperty(name="Bend", default=0.0, min=-100000.0, max=100000.0)

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.collection is not None

    def execute(self, context):
        mesh = obj = None
        try:
            vertices, faces, gain = _geometry(self.width, self.length, self.segments, self.bend)
            mesh = bpy.data.meshes.new("B3D Road")
            mesh.from_pydata(vertices, [], faces)
            if mesh.validate():
                raise ValueError("Invalid native road topology")
            mesh.update()
            obj = bpy.data.objects.new("B3D Road", mesh)
            obj["b3d_node"] = "B3D Road"
            obj["b3d_width"] = self.width
            obj["b3d_length"] = self.length
            obj["b3d_segments"] = self.segments
            obj["b3d_bend"] = self.bend
            obj["b3d_bend_gain"] = gain
            context.collection.objects.link(obj)
            context.view_layer.objects.active = obj
            obj.select_set(True)
        except (OSError, AttributeError, RuntimeError, ValueError) as error:
            if obj is not None:
                bpy.data.objects.remove(obj, do_unlink=True)
            if mesh is not None:
                bpy.data.meshes.remove(mesh)
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


def register():
    bpy.utils.register_class(MESH_OT_b3d_road)


def unregister():
    bpy.utils.unregister_class(MESH_OT_b3d_road)
