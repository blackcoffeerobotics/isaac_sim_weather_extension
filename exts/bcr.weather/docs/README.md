# BCR Weather

Visual weather for Isaac Sim: rain, storm, snow, fog and dust. Particles are real geometry in the stage, so every
camera (and RTX lidar) sees them, but they have no mass or collisions and add no physics load.

## Usage

1. Open a scene, then **Window → BCR Weather**.
2. Pick a preset and press **Start**. Several presets can run at once.
3. Edit any value: changes apply live, except fields marked `*`, which apply on the next **Start**.
4. **Save** stores the current values as a new preset file; **Load** adds presets from a preset file.

The built-in presets are in `bcr/weather/weather.yaml` inside the extension folder. Each running preset is placed
under `/World/Weather/<name>` in the stage.

## Options

| Option | What it does |
|---|---|
| `rate` | New particles per second |
| `lifetime` | Seconds each particle lives |
| `wind` | Constant drift x, y, z [m/s] |
| `particle_size` | Width, length [m] |
| `color`, `opacity` | Colour (0-255) and opacity (0-1) |
| `show_shape` | Draw the emitter shape in blue |
| `type`, `size`, `position` | Emitter shape (`box` or `cylinder`), size and centre [m] |
| `faces` | Box faces to emit from, e.g. `+x -x` or `all`; empty = whole box |
| `min_velocity`, `max_velocity` | Start speed range [m/s] |
| `direction` | Start direction |
| `gravity` | Scale of scene gravity (0 = none) |
| `gust`, `gust_period` | Extra wind in gusts [m/s] and its cycle [s] |
| `noise` | Random push [m/s²], e.g. snow flutter |
| `scale_rate` | Growth over life [m/s] |
| `fade` | Grow in and shrink out at birth and death |
| `particle` * | `streak` (rain) or `blob` |
| `material` * | `preview` (cheap, solid) or `pbr` (soft see-through) |
| `max_particles` * | Pool size: the cost cap |
| `light`, `light_height`, `light_angle`, `light_color` | Spot light above the emitter |
| `lightning`, `lightning_intensity` | Flashes per minute and brightness |
| `with` | Other presets to start and stop together, e.g. `fog` |

Live particles ≈ `rate × lifetime`, capped at `max_particles`: this sets both the density and the cost.

Tested with Isaac Sim 6.0 and 6.2. Full documentation is in the repository README.
