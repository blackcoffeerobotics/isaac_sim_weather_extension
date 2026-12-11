"""USD side of one weather preset: a PointInstancer that draws the particle pool, plus its material, emitter shape,
optional spot light and optional lightning."""

import carb
import numpy as np
from pxr import Gf, Sdf, UsdGeom, UsdLux, UsdShade, Vt

from .particles import Particles

SHAPE_COLOR = (0.25, 0.5, 1.0)
LIGHTNING_COLOR = (0.85, 0.9, 1.0)
RETILT_DEG = 2.0  # streak tilt is re-set only when it turns more than this


def set_soft_opacity(on):
    """Toggle RTX fractional cutout opacity. Without it, RTX Real-Time draws opacity as all-or-nothing. It is a
    scene-wide setting and costly with many overlapping particles, so it should be on only while needed."""
    carb.settings.get_settings().set_bool("/rtx/raytracing/fractionalCutoutOpacity", bool(on))


def _rgb(values):
    """0-255 colour -> Gf.Vec3f in 0-1."""
    return Gf.Vec3f(*(float(v) / 255.0 for v in values))


class Emitter:
    """One preset on the stage, under /World/Weather/<name>:
    - `particles`: PointInstancer with one prototype (unit cylinder along z for `streak`, unit sphere for `blob`)
    - `shape`: the emitter's box or cylinder, visible with show_shape
    - `light`: spot light shining down through the particles, if the preset has a `light` key
    - `lightning`: distant light that flashes, if the preset has a `lightning` key
    """

    def __init__(self, stage, name, cfg, gravity, ground_z, seed=0):
        self.name, self.cfg = name, cfg
        self.p = Particles(cfg, gravity, ground_z, seed)
        root = f"/World/Weather/{name}"
        UsdGeom.Xform.Define(stage, root)

        self.inst = UsdGeom.PointInstancer.Define(stage, f"{root}/particles")
        proto_path = f"{root}/particles/proto"
        if cfg.get("particle", "blob") == "streak":
            proto = UsdGeom.Cylinder.Define(stage, proto_path)
            proto.CreateRadiusAttr(0.5)
            proto.CreateHeightAttr(1.0)
            proto.CreateAxisAttr("Z")
        else:
            proto = UsdGeom.Sphere.Define(stage, proto_path)
            proto.CreateRadiusAttr(0.5)
        self.orient = proto.AddOrientOp(UsdGeom.XformOp.PrecisionDouble)  # streak tilt, see _tilt()
        self.inst.CreatePrototypesRel().SetTargets([Sdf.Path(proto_path)])
        self.inst.CreateProtoIndicesAttr(Vt.IntArray.FromNumpy(np.zeros(self.p.n, dtype=np.int32)))
        self.inst.CreatePositionsAttr(Vt.Vec3fArray.FromNumpy(self.p.pos.astype(np.float32)))
        self.inst.CreateScalesAttr(Vt.Vec3fArray.FromNumpy(self.p.scales().astype(np.float32)))

        mat = UsdShade.Material.Define(stage, f"{root}/Material")
        shader = UsdShade.Shader.Define(stage, f"{root}/Material/Shader")
        self._enable_opacity = None
        if cfg.get("material", "preview") == "pbr":
            # OmniPBR: soft see-through when opacity < 1, no specular
            shader.SetSourceAsset("OmniPBR.mdl", "mdl")
            shader.SetSourceAssetSubIdentifier("OmniPBR", "mdl")
            self._color = shader.CreateInput("diffuse_color_constant", Sdf.ValueTypeNames.Color3f)
            self._enable_opacity = shader.CreateInput("enable_opacity", Sdf.ValueTypeNames.Bool)
            shader.CreateInput("opacity_threshold", Sdf.ValueTypeNames.Float).Set(0.0)
            self._opacity = shader.CreateInput("opacity_constant", Sdf.ValueTypeNames.Float)
            shader.CreateInput("specular_level", Sdf.ValueTypeNames.Float).Set(0.0)
            shader.CreateInput("reflection_roughness_constant", Sdf.ValueTypeNames.Float).Set(1.0)
            out = shader.CreateOutput("out", Sdf.ValueTypeNames.Token)
            for port in ("surface", "displacement", "volume"):
                mat.CreateOutput(f"mdl:{port}", Sdf.ValueTypeNames.Token).ConnectToSource(out)
        else:
            # UsdPreviewSurface: cheap, for solid particles; opacity < 1 renders as glass
            shader.CreateIdAttr("UsdPreviewSurface")
            self._color = shader.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f)
            shader.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(1.0)
            self._opacity = shader.CreateInput("opacity", Sdf.ValueTypeNames.Float)
            mat.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), "surface")
        UsdShade.MaterialBindingAPI.Apply(proto.GetPrim()).Bind(mat)

        if cfg.get("type", "box") == "cylinder":
            self._shape = UsdGeom.Cylinder.Define(stage, f"{root}/shape")
            self._shape.CreateRadiusAttr(0.5)
            self._shape.CreateHeightAttr(1.0)
            self._shape.CreateAxisAttr("Z")
        else:
            self._shape = UsdGeom.Cube.Define(stage, f"{root}/shape")
            self._shape.CreateSizeAttr(1.0)
        self._shape.CreateDisplayColorAttr([Gf.Vec3f(*SHAPE_COLOR)])
        self._shape_at = self._shape.AddTranslateOp()
        self._shape_scale = self._shape.AddScaleOp()

        self._light = None
        if "light" in cfg:
            self._light = UsdLux.SphereLight.Define(stage, f"{root}/light")
            self._light.CreateRadiusAttr(0.1)
            self._light_at = self._light.AddTranslateOp()
            shaping = UsdLux.ShapingAPI.Apply(self._light.GetPrim())
            self._cone = shaping.CreateShapingConeAngleAttr()
            shaping.CreateShapingConeSoftnessAttr(0.3)

        self._bolt, self._bolt_level, self._flash = None, 0.0, -1.0  # _flash: time into the flash, -1 = none
        if "lightning" in cfg:
            self._bolt = UsdLux.DistantLight.Define(stage, f"{root}/lightning")  # shines straight down
            self._bolt.CreateAngleAttr(10.0)
            self._bolt.CreateColorAttr(Gf.Vec3f(*LIGHTNING_COLOR))
            self._bolt.CreateIntensityAttr(0.0)

        self._tilt_d = None
        self.refresh()

    def refresh(self):
        """Apply config edits made while running. `particle`, `material` and max_particles need a restart."""
        c = self.cfg
        self.p.refresh()
        self._color.Set(_rgb(c.get("color", (255, 255, 255))))
        self._opacity.Set(float(c.get("opacity", 1.0)))
        if self._enable_opacity is not None:
            self._enable_opacity.Set(self.see_through)
        self._tilt(force=True)

        size = [float(v) for v in c["size"]]
        if c.get("type", "box") == "cylinder":
            size[1] = size[0]
        size[2] = max(size[2], 0.02)  # a flat emitter still shows as a thin plate or disc
        self._shape_at.Set(Gf.Vec3d(*(float(v) for v in c["position"])))
        self._shape_scale.Set(Gf.Vec3f(*size))
        visibility = UsdGeom.Tokens.inherited if c.get("show_shape") else UsdGeom.Tokens.invisible
        self._shape.CreateVisibilityAttr().Set(visibility)

        if self._light is not None:
            x, y, z = (float(v) for v in c["position"])
            self._light_at.Set(Gf.Vec3d(x, y, z + float(c.get("light_height", 5.0))))
            self._light.CreateIntensityAttr().Set(float(c.get("light", 0.0)))
            self._light.CreateColorAttr().Set(_rgb(c.get("light_color", (255, 255, 255))))
            self._cone.Set(float(c.get("light_angle", 15.0)))

    def _tilt(self, force=False):
        """Point the streak prototype along mean start velocity + wind. All streaks share this one tilt. Re-tilting
        makes the renderer rebuild every instance, so it is skipped for changes under RETILT_DEG."""
        c = self.cfg
        if c.get("particle") != "streak":
            return
        v = self.p.dir * 0.5 * (float(c["min_velocity"]) + float(c["max_velocity"])) + self.p.wind_now()
        n = float(np.linalg.norm(v))
        d = v / n if n > 1e-9 else np.array([0.0, 0.0, 1.0])
        if not force and self._tilt_d is not None and float(d @ self._tilt_d) > np.cos(np.radians(RETILT_DEG)):
            return
        self._tilt_d = d
        self.orient.Set(Gf.Quatd(Gf.Rotation(Gf.Vec3d(0, 0, 1), Gf.Vec3d(*d)).GetQuat()))

    def _lightning(self, dt):
        """Random double flashes, `lightning` per minute on average, each 0.3 s: bright, dim, bright, off."""
        c = self.cfg
        rate = float(c.get("lightning", 0.0))
        if self._flash < 0.0 and rate > 0.0 and self.p.rng.random() < rate / 60.0 * dt:
            self._flash = 0.0
        level = 0.0
        if self._flash >= 0.0:
            self._flash += dt
            f = self._flash
            level = 1.0 if f < 0.07 or 0.15 < f < 0.3 else (0.15 if f < 0.3 else 0.0)
            if f >= 0.3:
                self._flash = -1.0
        if level != self._bolt_level:
            self._bolt_level = level
            self._bolt.CreateIntensityAttr().Set(level * float(c.get("lightning_intensity", 4000.0)))

    @property
    def see_through(self):
        """True when this preset draws see-through particles (pbr material, opacity < 1)."""
        return self._enable_opacity is not None and float(self.cfg.get("opacity", 1.0)) < 1.0

    @property
    def live(self):
        return self.p.live

    def step(self, dt):
        self.p.step(dt)
        self.inst.GetPositionsAttr().Set(Vt.Vec3fArray.FromNumpy(self.p.pos.astype(np.float32)))
        self.inst.GetScalesAttr().Set(Vt.Vec3fArray.FromNumpy(self.p.scales().astype(np.float32)))
        if float(self.cfg.get("gust", 0.0)):
            self._tilt()
        if self._bolt is not None:
            self._lightning(dt)
