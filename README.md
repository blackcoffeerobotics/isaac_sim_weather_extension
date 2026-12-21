# Isaac Sim Weather Extension

https://github.com/user-attachments/assets/6fca51c1-23e4-4af6-9c4c-abd13cace0a0

## About

BCR Weather is an Isaac Sim extension that adds visual weather to any scene: rain, storm, snow, fog and dust. The
effects are visual only and cheap to run: each preset is a single USD PointInstancer whose particles are spawned, moved
and removed in numpy every frame, with no mass, no collisions and no physics load. They are still real geometry in the
stage, so every camera and RTX lidar sees them.

**Compatibility:** tested on Isaac Sim 6.0 and 6.2 (Linux).

## Installation

Requires an [Isaac Sim](https://docs.isaacsim.omniverse.nvidia.com/6.2.0/) installation; everything else the
extension needs ships with it. Clone the repository on the machine that runs Isaac Sim:

```bash
git clone https://github.com/blackcoffeerobotics/isaac_sim_weather_extension.git
```

Then add it to Isaac Sim:

1. Open **Window → Extensions**, click **☰** (top left) and choose **Settings**.
2. Under **Extension Search Paths**, click **+** and add the `exts` folder of the clone:
    ```
    <path to>/isaac_sim_weather_extension/exts
    ```
3. Search for `weather`, select **BCR Weather** and switch on **Enabled**. Tick **Autoload** to load it at every start.

## Run

Open any scene, then **Window → BCR Weather**:

<p align="center"><img src="exts/bcr.weather/data/preview.png" alt="BCR Weather window next to a running storm" width="720"></p>

1. Pick a preset and press **Start**. Several presets can run at once.
2. Edit any value: changes apply live, except fields marked `*`, which apply on the next **Start**.
3. **Stop** removes that preset, **Stop all** removes everything.
4. **Save...** stores the current values as a new preset file (by default in `${data}/bcr.weather`), and **Load...**
   adds presets from a preset file.

The window can be docked like any Isaac Sim panel: drag its title bar onto a tab row, e.g. next to **Stage**.

## Built-in presets

Five ready-made presets ship with the extension. Start any of them as is, or use one as a starting point for your own.

<table>
  <tr>
    <td align="center"><img src="docs/media/rain.gif" alt="Rain preset" width="260"><br><b>Rain</b><br><sub>Steady rain, thin falling streaks</sub></td>
    <td align="center"><img src="docs/media/storm.gif" alt="Storm preset" width="260"><br><b>Storm</b><br><sub>Heavy rain, gusty wind, lightning and ground fog</sub></td>
    <td align="center"><img src="docs/media/snow.gif" alt="Snow preset" width="260"><br><b>Snow</b><br><sub>Slow flakes drifting and fluttering down</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/media/fog.gif" alt="Fog preset" width="260"><br><b>Fog</b><br><sub>Low, soft layer drifting over the ground</sub></td>
    <td align="center"><img src="docs/media/dust.gif" alt="Dust preset" width="260"><br><b>Dust</b><br><sub>A light haze of dust rolling across the ground in gusts</sub></td>
  </tr>
</table>

## Preset options

Every field in the window is one of these options. The built-in presets are defined in
[`weather.yaml`](exts/bcr.weather/bcr/weather/weather.yaml), one block per preset, plus `scene` (world `gravity` and
`ground_z`, shared by all presets).

| Option | Example | What it does |
|---|---|---|
| `type` | `box` | Emitter shape: `box` or `cylinder` |
| `size` | `[20.0, 20.0, 0.0]` | Emitter size [m] (cylinder: diameter, unused, height) |
| `position` | `[0.0, 0.0, 10.0]` | Emitter centre [m] |
| `faces` | `"+x -x"`, `"all"` | Box faces to emit from, moving straight out. Empty = whole box + `direction` |
| `rate` | `2000` | New particles per second |
| `lifetime` | `1.2` | Seconds each particle lives |
| `min_velocity`, `max_velocity` | `8.0`, `10.0` | Start speed range [m/s] |
| `direction` | `[0.0, 0.0, -1.0]` | Start direction |
| `gravity` | `0.0` | Scale of scene gravity (0 = none) |
| `wind` | `[8.0, 2.0, 0.0]` | Constant drift [m/s] |
| `gust`, `gust_period` | `6.0`, `5.0` | Extra wind in gusts [m/s] and its cycle [s] |
| `noise` | `1.5` | Random push [m/s²], e.g. snow flutter |
| `particle` | `streak` | Shape: `streak` (rain) or `blob` |
| `particle_size` | `[0.015, 0.8]` | Width, length [m] |
| `scale_rate` | `0.0` | Growth [m/s] |
| `color`, `opacity` | `[235, 240, 250]`, `1.0` | Colour (0–255) and opacity (0–1) |
| `material` | `preview` | `preview` (cheap, solid) or `pbr` (needed for opacity < 1) |
| `fade` | `true` | Grow in and shrink out at birth and death |
| `max_particles` | `3000` | Fixed pool size: the cost cap |
| `show_shape` | `false` | Draw the emitter shape in blue |
| `light`, `light_height`, `light_angle`, `light_color` | `300000`, `6.0`, `14.0`, `[255, 240, 210]` | Spot light above the emitter (intensity, height [m], cone half-angle [deg], colour) |
| `lightning`, `lightning_intensity` | `15.0`, `4000.0` | Flashes per minute and flash brightness |
| `with` | `"fog"` | Other presets to start and stop together |

Live particles ≈ `rate × lifetime`, capped at `max_particles`. This sets both the density and the cost.
