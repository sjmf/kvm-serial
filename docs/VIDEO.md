# Video Subsystem

This document describes the video implementation used by the GUI. kvm-serial captures video through Qt's `QtMultimedia` module. Qt wraps the
three native camera stacks (AVFoundation on macOS, DirectShow on Windows, V4L2
on Linux, reached through GStreamer's `camerabin` and `v4l2src`) behind a single API and delivers frames directly into a
`QGraphicsVideoItem` that lives in the GUI's scene.

## Overview

Video capture is implemented with QtMultimedia end-to-end:

- device enumeration: `QCameraInfo.availableCameras()`
- capability probing: `QCamera(...).load()`, `wait_for_loaded()`, then
  `supportedViewfinderSettings()`
- active capture: `QCamera(...).setViewfinder(QGraphicsVideoItem)`, `load()`,
  viewfinder settings with a pixel format the item can draw, then `start()`

Relevant code:

- backend enumeration and capability model:
  [kvm_serial/backend/video.py](https://github.com/sjmf/kvm-serial/blob/main/kvm_serial/backend/video.py)
- GUI camera lifecycle and rendering:
  [kvm_serial/kvm.py](https://github.com/sjmf/kvm-serial/blob/main/kvm_serial/kvm.py)

## Architecture

```text
QCameraInfo.availableCameras()  ─┐
    (device list)                │
                                 ├─►  kvm_serial/backend/video.py
QCamera(info).supportedViewfinder│    enumerate_cameras() → List[CameraProperties]
Settings() (resolutions/fps)    ─┘

kvm_serial/kvm.py
  KVMQtGui._set_camera(camera, width, height):
    QCamera(camera.info)
      .setViewfinder(self.video_item)   # QGraphicsVideoItem in video_scene
      .load() + wait_for_loaded()       # settings list is empty until loaded
      .setViewfinderSettings(...)       # resolution + pixel format from
                                        #   _pick_viewfinder_settings()
      .start()                          # Qt streams frames into video_item
```

## Data Model

`CameraProperties` in [kvm_serial/backend/video.py](https://github.com/sjmf/kvm-serial/blob/main/kvm_serial/backend/video.py)
stores what the GUI needs to drive menus and opening:

| Field | Type | Source / Meaning |
|---|---|---|
| `index` | `int` | Position in Qt's enumerated list (GUI list index, not OS device index) |
| `name` | `str` | `QCameraInfo.description()` fallback chain |
| `unique_id` | `str` | `QCameraInfo.deviceName()` (or index fallback) |
| `width`, `height` | `int` | Default resolution dimensions used by GUI status/mapping fallbacks |
| `fps` | `int` | Max `maximumFrameRate()` observed across supported viewfinder settings |
| `resolutions` | `List[Tuple[int, int]]` | Unique supported resolutions from `supportedViewfinderSettings()` |
| `default_resolution` | `Tuple[int, int]` | Active/default resolution chosen during probe |
| `info` | `Optional[QCameraInfo]` | Live Qt camera descriptor passed to `QCamera(...)` when opening |

## Enumeration Flow

`enumerate_cameras()` probes each `QCameraInfo` by:

1. creating `QCamera(info)`
2. calling `load()`
3. waiting for loaded state via `wait_for_loaded()`
4. reading `supportedViewfinderSettings()`
5. calling `unload()`

`wait_for_loaded()` spins a local `QEventLoop` with a timeout
(`PROBE_TIMEOUT_MS`, currently 2000 ms). This keeps probing robust when a
backend is slower to report loaded status. AVFoundation and DirectShow load
synchronously, but the GStreamer camerabin backend Qt5 uses on Linux returns
from `load()` while still in `LoadingStatus`, with an empty
`supportedViewfinderSettings()` list. The wait returns immediately if the
camera is already loaded or `UnavailableStatus`, and stops early on any status
change that ends loading.

## GUI Lifecycle

In [kvm_serial/kvm.py](https://github.com/sjmf/kvm-serial/blob/main/kvm_serial/kvm.py):

- `__init_video()` creates:
    - `QGraphicsScene`
    - `VideoGraphicsView` (custom subclass)
    - `QGraphicsVideoItem` (`self.video_item`)
- `video_item.nativeSizeChanged` is connected to
  `_on_video_native_size_changed()`

`__init_timers()` defers `__init_devices()` with `QTimer.singleShot(0, ...)`, so
device setup runs after the event loop starts. `__init_devices()` fills the device
menus, resolves the settings path, then schedules `_load_settings()` 10 ms later.

`_populate_video_devices()` calls `enumerate_cameras()`, then:

1. fills the video menu
2. selects the first camera by default (sets `video_var = 0`) without opening the device
3. populates the resolution menu from cached capabilities for device 0

Actual camera opening is deferred to `_load_settings()`, which is the single
source of truth for applying the saved camera choice and saved resolution.
`_load_settings()` sets `video_var` to the camera whose `unique_id` matches the
saved `video_device_id`, or, when none matches (or the settings file predates it),
to the saved `video_device` position. It then loads `resolution_var` from settings, then calls `_populate_resolution_menu()` for the active device.
That rebuilds the resolution menu and, when the device supports the saved
resolution, opens the camera at it in a single `_set_camera(...)` call. When no
resolution is saved, or the device doesn't support it,
`_populate_resolution_menu()` clears `resolution_var` without opening the camera,
and `_load_settings()` then opens the camera at its default resolution.

**Options → Video Device → Refresh Devices** re-enumerates cameras
(`_refresh_video_devices()`). If the active camera is still present, matched by
`unique_id`, it keeps streaming and only its position in the list is updated.
Otherwise the first camera found is opened, or video stops if there are none.

### Telling devices apart

Positions aren't stable between launches: on macOS, opening a camera moves it to
the front of `QCameraInfo.availableCameras()`, and on Linux the order follows the
order devices were plugged in. So the GUI remembers a camera by
`CameraProperties.unique_id`, from `stable_device_id()` in
[kvm_serial/backend/video.py](https://github.com/sjmf/kvm-serial/blob/main/kvm_serial/backend/video.py):

| Platform | `unique_id` | Stays with the device? |
|---|---|---|
| macOS | AVFoundation `uniqueID`, from `QCameraInfo.deviceName()` | Yes |
| Windows | DirectShow PnP path, from `QCameraInfo.deviceName()` | Yes, while it's in the same USB port |
| Linux | The `/dev/v4l/by-path/` link for the `/dev/videoN` node (the node itself if there is no link) | Yes, while it's in the same port |

Menu checkmarks go by position in the current list, not by label. Devices that
report the same name are numbered in the menu and status bar by list order, e.g.
"USB Video (1)" and "USB Video (2)" (`camera_labels()`), so the numbers can change
between launches when the order does.

## Opening and Switching Cameras

`_set_camera(camera, width=None, height=None)` in
[kvm_serial/kvm.py](https://github.com/sjmf/kvm-serial/blob/main/kvm_serial/kvm.py):

1. stops/unloads any previously active `self.qcamera` (`_stop_camera()`)
2. creates a new `QCamera(camera.info)`
3. attaches sink: `setViewfinder(self.video_item)`
4. calls `load()` and waits for loaded state via `wait_for_loaded()`, so
    `supportedViewfinderSettings()` is populated before a format is picked
5. applies `QCameraViewfinderSettings` from `_pick_viewfinder_settings()` for the
    requested resolution, or for the camera's `default_resolution` when none is given
6. starts capture with `start()`

The wait spins a nested event loop, so a menu action can call `_set_camera(...)`
again before the first call finishes. The outer call then finds that
`self.qcamera` has been replaced and returns without touching or starting the
newer camera.

Errors from Qt camera initialization are routed to
`_on_camera_initialization_error()` via `self.qcamera.error.connect(...)`.

## Pixel Format Selection

`QGraphicsVideoItem` draws through `QPainterVideoSurface`, which can't render
every format a camera offers. Without an explicit pixel format, Qt takes the first
one in `supportedViewfinderSettings()`, which for many webcams and capture cards
is one the surface can't draw: the result is "Failed to start viewfinder" or a
black screen.

`_pick_viewfinder_settings(width, height)` reads the formats the camera offers at
that resolution and picks:

1. the first of ARGB32, BGRA32 and NV12 that it offers
2. otherwise, an offered format not known to fail on this platform:
    - macOS (AVFoundation): UYVY and YUYV fail
    - Windows (DirectShow): Jpeg (MJPG) fails; YUYV works
    - Linux (GStreamer): no failures recorded
3. otherwise, an offered format anyway, with a warning that the feed will likely
    be black

It returns `None` when the camera offers nothing at that resolution, and
`_set_camera()` then lets Qt choose.

## Resolution Behavior

- The resolution menu is built from `CameraProperties.resolutions`
  (`_populate_resolution_menu`): **Use Default**, which clears the override,
  then the supported resolutions, largest first.
- `resolution_var` stores the selected override as `WIDTHxHEIGHT`.
- If saved/selected resolution is unsupported for a newly selected camera,
  code falls back to that camera's default resolution and resets menu state.

## Native Size and Coordinate Mapping

`_on_video_native_size_changed()` updates `video_item` size and scene rect when
the first decoded frame reports its real dimensions, then re-applies the scale
mode.

**View → Scale Video** either fits the video to the window, keeping its aspect
ratio, or fixes the scale at 1:4, 1:2, 1:1 or 2:1 (`_apply_scale_mode()`).
**View → Resize Window to Video** resizes the window so the view matches the video
at the current scale, or at 1:1 in fit mode.

Mouse coordinate mapping and status reporting rely on `_camera_resolution()`,
which prefers `video_item.nativeSize()` and falls back to camera/default values.

## Screenshot Path

`_grab_video_frame()` captures the current video by rendering the scene into a
`QPixmap` at native video size when available.

If native size is not available yet (for example, very early startup), it
falls back to `video_view.grab()`.

## Linux Runtime Dependencies

QtMultimedia requires system runtime libraries/plugins on Linux.
If they are missing, importing `PyQt5.QtMultimedia` will fail in
[kvm_serial/backend/video.py](https://github.com/sjmf/kvm-serial/blob/main/kvm_serial/backend/video.py).

Camera capture also needs GStreamer's `camerabin` element
(`gstreamer1.0-plugins-bad`, or `gstreamer1.0-plugins-extra` from Ubuntu 26.04)
and `v4l2src` (`gstreamer1.0-plugins-good`).
Without `camerabin`, enumeration still lists the V4L2 devices, but each camera
stays in `UnavailableStatus` and never opens.

Install guidance is maintained in
[docs/INSTALLATION.md](./INSTALLATION.md).
