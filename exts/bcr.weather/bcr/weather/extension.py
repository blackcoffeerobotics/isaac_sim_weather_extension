"""Weather window and per-frame update. Pick a preset, edit its values, start or stop it on the open stage.

Edits apply at once to a running emitter, except fields marked * (applied on the next Start). Emitters run on Kit's
update event, so particles keep moving while the timeline is paused.
"""

import copy
import os
import time
from pathlib import Path

import carb
import carb.tokens
import omni.ext
import omni.kit.app
import omni.ui as ui
import omni.usd
import yaml
from omni.kit.menu.utils import MenuItemDescription, add_menu_items, remove_menu_items

from .emitter import Emitter, set_soft_opacity

PRESETS = Path(__file__).resolve().parent / "weather.yaml"
USER_DIR = "${data}/bcr.weather"  # saved presets; the extension folder may be read-only

CHOICES = {"type": ["box", "cylinder"], "particle": ["streak", "blob"], "material": ["preview", "pbr"]}
ON_START = {"particle", "material", "max_particles"}  # need a new prototype, material or pool
BASIC = ("rate", "lifetime", "wind", "particle_size", "color", "opacity", "show_shape")  # the rest go under Advanced
HELP = {  # label tooltips
    "type": "emitter shape: box or cylinder",
    "size": "emitter size [m] (cylinder: diameter, -, height)",
    "position": "emitter centre [m]",
    "rate": "new particles per second",
    "lifetime": "seconds each particle lives",
    "min_velocity": "lowest start speed [m/s]",
    "max_velocity": "highest start speed [m/s]",
    "direction": "start direction (normalised)",
    "particle_size": "width, length [m]",
    "scale_rate": "growth [m/s]",
    "gravity": "x scene gravity (0 = none)",
    "wind": "constant drift x, y, z [m/s]",
    "noise": "random push [m/s^2]",
    "particle": "shape: streak (rain) or blob",
    "color": "red, green, blue (0-255)",
    "opacity": "0 clear .. 1 solid",
    "fade": "grow in / shrink out at birth and death",
    "max_particles": "pool size: the cost cap",
    "show_shape": "draw the emitter's box / cylinder (blue)",
    "light": "spot light above the emitter, pointing down (intensity; 0 = off)",
    "light_height": "light height above the emitter [m]",
    "light_angle": "light cone half-angle [deg]",
    "light_color": "light red, green, blue (0-255)",
    "gust": "extra wind in gusts, along the wind [m/s] (0 = steady wind)",
    "gust_period": "about how long a gust cycle takes [s]",
    "lightning": "lightning flashes per minute on average (0 = none)",
    "lightning_intensity": "flash brightness (the sun is ~350)",
    "with": "other presets to start and stop together with this one, e.g. fog",
    "faces": "box faces to emit from, moving straight out: e.g. +x -x, or all; empty = whole box + direction",
    "material": "preview: plain USD (cheap, glass if opacity < 1); pbr: OmniPBR (soft see-through)",
}
LABEL_W = 110
TITLE = "BCR Weather"  # window title and Window menu entry
IDLE = "Nothing running. Pick a preset and press Start."


class WeatherExtension(omni.ext.IExt):
    def on_startup(self, ext_id):
        self._extra = []  # preset files saved or loaded this session, re-read on Reload yaml
        self._source = {}  # preset name -> file it came from (None = weather.yaml)
        self._index, self._dialog, self._note = 0, None, ""  # _note: status message kept across a window rebuild
        self._load_config()
        self._emitters, self._ms = {}, {}
        self._last_status = 0.0
        self._adv_collapsed = True
        self._soft_allowed = True  # see-through checkbox; unticked forces the RTX setting off
        self._soft_on = False
        self._soft_label = None
        self._build_window()
        self._menu = [MenuItemDescription(name=TITLE, onclick_fn=self._show)]
        add_menu_items(self._menu, "Window")
        self._sub = omni.kit.app.get_app().get_update_event_stream().create_subscription_to_pop(
            self._on_update, name="bcr.weather")

    def on_shutdown(self):
        self._sub = None
        remove_menu_items(self._menu, "Window")
        self._stop_all()
        set_soft_opacity(False)
        if self._dialog:
            self._dialog.destroy()
            self._dialog = None
        if self._window:
            self._window.destroy()
            self._window = None

    def _load_config(self):
        """weather.yaml, then every saved or loaded preset file."""
        self._cfg = yaml.safe_load(PRESETS.read_text())
        self._source = {k: None for k in self._cfg}
        for path in self._extra:
            if Path(path).is_file():
                self._merge(yaml.safe_load(Path(path).read_text()) or {}, path)
        self._names = [k for k in self._cfg if k != "scene"]
        self._index = min(self._index, len(self._names) - 1)

    def _merge(self, data, src):
        """Add the presets in data as new entries and return their names. A name already taken by another file gets
        the file name as prefix (e.g. mine_dust), so built-in presets are never replaced."""
        names = []
        for k, v in data.items():
            if k == "scene" or not isinstance(v, dict):
                continue
            key = k if k not in self._cfg or self._source.get(k) == src else f"{Path(src).stem}_{k}"
            self._cfg[key], self._source[key] = v, src
            names.append(key)
        return names

    def _show(self):
        self._window.visible = True
        self._window.focus()

    @property
    def _preset(self):
        return self._names[self._index]

    # --- window ---
    def _build_window(self):
        self._window = ui.Window(TITLE, width=420, height=500)
        self._window.frame.set_build_fn(self._build_contents)

    def _build_contents(self):
        with ui.VStack(spacing=4):
            with ui.HStack(height=22, spacing=4):
                ui.Label("preset", width=LABEL_W)
                self._combo = ui.ComboBox(self._index, *self._names)
                ui.Button("Save...", width=60, clicked_fn=self._save_dialog,
                          tooltip="save the current values as a new preset file (file name = preset name)")
                ui.Button("Load...", width=60, clicked_fn=self._load_dialog,
                          tooltip="add the presets from a preset yaml to the list")
            with ui.ScrollingFrame():
                self._fields = ui.Frame(build_fn=self._build_fields)
            with ui.HStack(height=26, spacing=4):
                ui.Button("Start", clicked_fn=self._start)
                ui.Button("Stop", clicked_fn=self._stop)
                ui.Button("Stop all", clicked_fn=self._stop_all)
                ui.Button("Reload yaml", clicked_fn=self._reload)
            ui.Label("Changes apply live, except fields marked * (they apply on the next Start).",
                     height=0, word_wrap=True, style={"color": 0xFF9A9A9A})
            self._status = ui.Label(self._note or self._status_text(), word_wrap=True, height=40)
            self._note = ""
        self._combo.model.add_item_changed_fn(lambda m, item: self._select(m.get_item_value_model().as_int))

    def _select(self, index):
        self._index = index
        self._fields.rebuild()

    def _build_fields(self):
        """The selected preset's fields: Basic open, Advanced folded (fold state kept across presets)."""
        c = self._cfg[self._preset]
        with ui.VStack(spacing=6, height=0):
            with ui.CollapsableFrame("Basic", height=0):
                with ui.VStack(spacing=3, height=0):
                    for key in (k for k in BASIC if k in c):
                        self._row(key, c[key])
            adv = ui.CollapsableFrame("Advanced", collapsed=self._adv_collapsed, height=0)
            adv.set_collapsed_changed_fn(lambda v: setattr(self, "_adv_collapsed", v))
            with adv:
                with ui.VStack(spacing=3, height=0):
                    for key in (k for k in c if k not in BASIC):
                        self._row(key, c[key])
                    with ui.HStack(height=22, spacing=2):  # scene-wide setting
                        ui.Label("see-through", width=LABEL_W,
                                 tooltip="RTX fractional cutout opacity (whole scene, costly with many particles): "
                                         "on only while a running pbr preset has opacity < 1; untick to force off")
                        soft = ui.CheckBox(width=20)
                        soft.model.set_value(self._soft_allowed)
                        soft.model.add_value_changed_fn(lambda m: self._allow_soft(m.as_bool))
                        self._soft_label = ui.Label("")
                    self._show_soft()

    def _row(self, key, val):
        """number -> field, list -> one field per entry, text -> dropdown, true/false -> checkbox."""
        with ui.HStack(height=22, spacing=2):
            ui.Label(key + (" *" if key in ON_START else ""), width=LABEL_W, tooltip=HELP.get(key, ""))
            if isinstance(val, bool):  # before int: bool is an int in Python
                cb = ui.CheckBox(width=20)
                cb.model.set_value(val)
                cb.model.add_value_changed_fn(lambda m, k=key: self._set(k, None, m.as_bool))
            elif isinstance(val, str) and key not in CHOICES:  # free text, e.g. faces
                f = ui.StringField()
                f.model.set_value(val)
                f.model.add_value_changed_fn(lambda m, k=key: self._set(k, None, m.as_string))
            elif isinstance(val, str):
                opts = CHOICES.get(key, [val])
                combo = ui.ComboBox(opts.index(val) if val in opts else 0, *opts)
                combo.model.add_item_changed_fn(
                    lambda m, _, k=key, o=opts: self._set(k, None, o[m.get_item_value_model().as_int]))
            elif isinstance(val, list):
                for i, v in enumerate(val):
                    self._number(key, i, v)
            else:
                self._number(key, None, val)

    def _number(self, key, i, value):
        if isinstance(value, int):
            f = ui.IntField()
            f.model.set_value(value)
            f.model.add_value_changed_fn(lambda m, k=key, i=i: self._set(k, i, m.as_int))
        else:
            f = ui.FloatField(precision=3)
            f.model.set_value(float(value))
            f.model.add_value_changed_fn(lambda m, k=key, i=i: self._set(k, i, m.as_float))

    # --- actions ---
    def _set(self, key, i, value):
        """Write a field into the preset's config and apply it to the running emitter, if any."""
        name = self._preset
        c = self._cfg[name]
        if (c[key] if i is None else c[key][i]) == value:
            return
        if i is None:
            c[key] = value
        else:
            c[key][i] = value
        em = self._emitters.get(name)
        carb.log_info(f"{name}.{key}{'' if i is None else f'[{i}]'} = {value}")
        if em is not None:
            if key in ON_START:
                self._status.text = f"{name}: '{key}' changed. Press Start to apply it."
            else:
                em.refresh()
                self._update_soft()

    def _reload(self):
        """Revert to the values in the files (weather.yaml and loaded ones), also for running emitters."""
        self._load_config()
        self._retarget()
        self._window.frame.rebuild()

    def _retarget(self):
        """Point running emitters at the current config and apply it."""
        for name, em in self._emitters.items():
            if name in self._cfg:
                em.cfg = em.p.cfg = self._cfg[name]
                em.refresh()
        self._update_soft()

    # --- save / load preset files ---
    def _file_dialog(self, title, button, handler, filename=""):
        """Open Kit's file picker in the user preset folder; handler(path) runs on the chosen file."""
        from omni.kit.window.filepicker import FilePickerDialog

        def apply(name, dirname):
            self._dialog.hide()
            if not name:
                return
            path = os.path.join(dirname, name) if dirname else name
            if path.startswith("file:"):
                path = path[len("file:"):]
            try:
                handler(path)
            except Exception as e:  # bad file or no permission: report it and keep running
                self._status.text = f"{title} failed: {e}"
                carb.log_warn(f"{title} failed: {e}")

        if self._dialog:
            self._dialog.destroy()
        self._dialog = FilePickerDialog(title, apply_button_label=button, click_apply_handler=apply)
        start = Path(carb.tokens.get_tokens_interface().resolve(USER_DIR))
        start.mkdir(parents=True, exist_ok=True)
        self._dialog.show(str(start))
        if filename:
            try:
                self._dialog.set_filename(filename)
            except AttributeError:  # older file picker without set_filename
                pass

    def _save_dialog(self):
        self._file_dialog("Save as new preset", "Save", self._save, f"{self._preset}_custom.yaml")

    def _save(self, path):
        """Save the selected preset's current values as a new preset; the file name is the preset name
        (my_dust.yaml -> my_dust). The original preset is not changed."""
        path = Path(path)
        if path.suffix not in (".yaml", ".yml"):
            path = path.with_suffix(".yaml")
        name = path.stem.replace(" ", "_")
        if name in self._cfg and self._source.get(name) != str(path):
            self._status.text = f"'{name}' already exists: pick another file name."
            return
        data = {name: copy.deepcopy(self._cfg[self._preset])}
        header = f"# Weather preset '{name}', based on '{self._preset}'\n"
        path.write_text(header + yaml.safe_dump(data, sort_keys=False, default_flow_style=None))
        self._add_file(str(path), data)
        self._status.text = self._note = f"Saved new preset '{name}' to {path}"
        carb.log_info(f"saved preset {name} to {path}")

    def _load_dialog(self):
        self._file_dialog("Load presets", "Load", self._load)

    def _load(self, path):
        """Add the presets in a preset file (one or several, like weather.yaml) to the list."""
        data = yaml.safe_load(Path(path).read_text()) or {}
        names = self._add_file(path, data)
        if not names:
            self._status.text = f"No presets found in {path}"
            return
        self._status.text = self._note = f"Loaded {', '.join(names)} from {Path(path).name}"
        carb.log_info(f"loaded {names} from {path}")

    def _add_file(self, path, data):
        """Merge a file's presets, remember the file for Reload yaml and select the first new preset."""
        names = self._merge(data, path)
        if not names:
            return names
        if path not in self._extra:
            self._extra.append(path)
        self._names = [k for k in self._cfg if k != "scene"]
        self._index = self._names.index(names[0])
        self._retarget()
        self._window.frame.rebuild()
        return names

    def _start(self):
        """Start the selected preset and the presets named in its `with` (e.g. storm with fog)."""
        name = self._preset
        names = [name] + [w for w in str(self._cfg[name].get("with", "")).split() if w in self._cfg and w != name]
        sc = self._cfg["scene"]
        stage = omni.usd.get_context().get_stage()
        for n in names:
            self._stop(n, companions=False)  # restart with a fresh pool
            self._emitters[n] = Emitter(stage, n, self._cfg[n], sc["gravity"], sc["ground_z"],
                                        seed=len(self._emitters))
            self._ms[n] = 0.0
        self._update_soft()

    def _stop(self, name=None, companions=True):
        """Stop a preset and the presets started with it through `with`."""
        name = name or self._preset
        if companions:
            for w in str(self._cfg.get(name, {}).get("with", "")).split():
                if w != name:
                    self._stop(w, companions=False)
        if self._emitters.pop(name, None) is not None:
            stage = omni.usd.get_context().get_stage()
            if stage:
                stage.RemovePrim(f"/World/Weather/{name}")
                root = stage.GetPrimAtPath("/World/Weather")
                if root and not root.GetChildren():  # last preset stopped: remove the empty parent too
                    stage.RemovePrim(root.GetPath())
        if not self._emitters:
            self._status.text = IDLE
        self._update_soft()

    def _allow_soft(self, on):
        self._soft_allowed = on
        self._update_soft()

    def _update_soft(self):
        """Turn the see-through RTX setting on only while a running emitter needs it."""
        self._soft_on = self._soft_allowed and any(em.see_through for em in self._emitters.values())
        set_soft_opacity(self._soft_on)
        self._show_soft()

    def _show_soft(self):
        if self._soft_label is not None:
            self._soft_label.text = "now on" if self._soft_on else "now off"

    def _stop_all(self):
        for name in list(self._emitters):
            self._stop(name)

    def _on_update(self, e):
        if not self._emitters:
            return
        dt = min(float(e.payload["dt"]), 0.1)  # cap, so a long frame doesn't throw particles far
        for name, em in list(self._emitters.items()):
            if not em.inst.GetPrim().IsValid():  # stage closed or prim deleted
                del self._emitters[name]
                self._update_soft()
                continue
            t = time.perf_counter()
            em.step(dt)
            ms = 1000.0 * (time.perf_counter() - t)
            self._ms[name] = 0.9 * self._ms[name] + 0.1 * ms
        now = time.perf_counter()
        if now - self._last_status > 0.5:
            self._last_status = now
            self._status.text = self._status_text()

    def _status_text(self):
        """One line per running emitter, or a hint when none is running."""
        if not self._emitters:
            return IDLE
        return "\n".join(f"Running {n}: {em.live:,} particles, {self._ms.get(n, 0.0):.2f} ms/frame"
                         for n, em in self._emitters.items())
