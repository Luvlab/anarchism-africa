# FrameForge

Non-destructive AI VFX inside **DaVinci Resolve** and **Blender**: grab the current frame, edit it in layers
(remove, change, add, relight, upscale to 8K), animate the result with the original clip as motion reference,
then put it back on the timeline and verify registration with a Difference composite.

One engine, two hosts. The engine is plain-stdlib Python plus a local browser panel, so it runs in the
interpreters Resolve and Blender embed, with nothing to `pip install`.

```
core/frameforge/        engine: providers, job queue, node-graph executor, local server, panel UI
resolve/                DaVinci Resolve host (+ optional Workflow Integration wrapper for Studio)
blender/                Blender add-on (4.2+, tested on 5.3)
tests/                  unit tests, headless-browser panel test, in-Blender smoke test
install.py              installer / packager
```

## Install

**DaVinci Resolve** (free or Studio, 18.5+; needs a system Python 3.8+)

```bash
python3 install.py resolve
```

Restart Resolve, then **Workspace > Scripts > Utility > FrameForge**. The panel opens in your browser.
Studio users can also add a docked **Workspace > Workflow Integrations > FrameForge** entry with
`python3 install.py resolve --integration` (may need `sudo`; requires *Preferences > System > General >
External scripting using = Local*).

**Blender**

```bash
python3 install.py blender
```

Then *Preferences > Get Extensions > Install from Disk* and pick `dist/frameforge_blender.zip`
(or run `python3 install.py blender --install`). Open the sidebar (N) in the 3D Viewport, Sequencer or
Image Editor and click **Start FrameForge**.

**Try it without either app:** `cd core && python3 -m frameforge --mock`

## Keys and cost

There is no subscription: you pay the model provider per run. Add keys under **Settings**
(stored owner-only in `~/.frameforge/config.json`; `FAL_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`
environment variables win).

| Provider | Used for | Notes |
|---|---|---|
| fal.ai | Nano Banana 3 / Pro / 2, HappyWan, Seedance 2.5, Topaz | default; billed at fal's listed price |
| Google Gemini | image edits with your own Gemini key | |
| ComfyUI | anything you can build as a workflow | local and free; see below |
| Anthropic | the **Assist** prompt writer | `ant auth login` or an API key |

Models live in `core/frameforge/models.json`. Adding a fal endpoint is one entry naming its input fields
(`prompt`, `images`/`image`, `mask`, `videos`/`video`); you can also paste entries under *Settings > Custom models*.

**ComfyUI:** export a workflow with *Save (API format)*, use the placeholders `{{prompt}}`, `{{image}}`,
`{{image2}}`, `{{mask}}`, `{{video}}` in its inputs, and set its path in Settings.

## Workflow

1. **Frame > Grab frame.** Resolve exports the graded timeline frame at full resolution; Blender renders,
   or grabs the viewport, sequencer or last render.
2. **Select** with brush, rectangle or lasso, pick **Remove / Change / Add / Relight / Free**, optionally
   drop a **Reference** image, and **Generate**. Only a padded crop around the selection goes to the model,
   and the result is pasted back through a feathered mask, so everything outside the selection stays
   bit-identical and the patch keeps the frame's native resolution. Models that accept a mask get one;
   the others get a magenta guide image.
3. Every generation is a **layer**: hide, fade or delete it at any time. The **Diff** view is the
   pixel-change patch (black = untouched); **Split** wipes against the original. The stack is saved per project.
4. **Relight** offers presets plus a light direction and height; **Upscale** sends the flattened frame to an upscaler.
5. **Video:** *Use as video start* for the look, *Grab from host* for the motion and camera reference
   (the used range of the source clip, trimmed with ffmpeg, or a render of the range), write the shot, generate.
6. In the **Jobs** column: **Import** places the result on the track above the original clip (Resolve) or the
   channel above the active strip (Blender). **Verify** flips that overlay to a Difference composite to check
   alignment; in Resolve it can instead build `MediaIn > FF_Generated > FF_Align (Transform) > FF_Merge` in
   Fusion, ready to mask and blend. **Scan frames** lists frames the model repeated instead of generating.
7. **Node Studio** wires the same steps into a graph (frame, prompt, assistant, edit, clip, video, output) and runs it in one go.

## Development

```bash
python3 -m unittest discover -s tests                                  # engine, server, Resolve host (faked API)
node tests/e2e_panel.js                                                # panel in a headless browser (playwright)
blender -b --factory-startup --python tests/blender_smoke.py           # add-on inside Blender
```

The panel server binds to 127.0.0.1 only, requires a per-launch token cookie, and rejects foreign Host headers.

## Status

The engine, panel and Blender add-on are covered by the tests above.

The Resolve host was run against DaVinci Resolve Studio 21.2.1 (Mac App Store edition) with
`python3 tests/resolve_live.py`, which works in its own "FrameForge Test" project: frame capture, source trim,
render-from-timeline, placing stills and video above the clip (cut to its exact length), Difference/Normal on
the timeline, and the Fusion `MediaIn1 + FF_Generated > FF_Align > FF_Merge` comp all pass, and a still
laid over its own frame in Difference comes out black.

Notes from that run:

- Resolve is found wherever it is installed (external drives, Studio and App Store bundles); set `RESOLVE_APP`
  to override.
- The App Store edition is sandboxed. It can only read and write its own container and `~/Movies`, so all media
  goes through `~/Movies/FrameForge` (override with `FRAMEFORGE_EXCHANGE`), and its Workspace > Scripts menu
  cannot run the panel. Start it with `~/.frameforge/FrameForge for Resolve.command`, which `install.py resolve`
  creates. External scripting must be set to Local in Preferences > System > General.
- Not yet run: the Workspace > Scripts launcher and the Workflow Integration wrapper on the non-App-Store
  edition, Resolve on Windows/Linux, and any paid model call (fal, Gemini, ComfyUI, Claude).
