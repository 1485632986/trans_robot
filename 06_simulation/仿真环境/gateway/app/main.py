"""FastAPI application: REST + WebSocket gateway for the inspection robot sim.

Endpoints (all under /api/v1, plus WS /ws/telemetry on the same port):
- POST   /api/v1/tasks          create a task (explicit points or route=full)
- GET    /api/v1/tasks          list tasks
- GET    /api/v1/tasks/{id}     task detail
- DELETE /api/v1/tasks/{id}     cancel task (publishes task_cancel) + remove
- POST   /api/v1/robot/cmd      manual jog / PTZ control (validated, forwarded)
- POST   /api/v1/sim/inject     anomaly injection (validated, forwarded)
- GET    /api/v1/snapshot?cam=  latest visible/thermal snapshot file
- GET    /api/v1/scene          inspection points from scene.yaml
- GET    /api/v1/health         liveness + MQTT connectivity + task count
- WS     /ws/telemetry          telemetry stream: replay last 50, then live
"""

import asyncio
import json
import logging
import re
import uuid
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml
from fastapi import FastAPI, HTTPException, Query, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from starlette.websockets import WebSocketDisconnect

from . import config
from .mqtt_client import MqttGateway
from .store import TaskStore

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("gateway.main")

# --- singletons shared by REST and WS handlers ---------------------------------
store = TaskStore()
mqttgw = MqttGateway(store)


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Start MQTT on startup, stop it on shutdown."""
    loop = asyncio.get_running_loop()
    mqttgw.start(loop=loop)
    logger.info(
        "gateway up: mqtt=%s:%s robot_id=%s snap_dir=%s scene=%s",
        config.MQTT_HOST, config.MQTT_PORT, config.ROBOT_ID,
        config.SNAP_DIR, config.SCENE_FILE,
    )
    yield
    mqttgw.stop()
    logger.info("gateway stopped")


app = FastAPI(
    title="Inspection Robot Simulation Gateway",
    version="0.1.0",
    lifespan=lifespan,
)

# MVP runs on an intranet without auth, so CORS is wide open on purpose.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --- request models ---------------------------------------------------------------

class TaskCreate(BaseModel):
    points: Optional[List[str]] = None
    route: Optional[str] = None  # "full" = all scene points in order
    # Free-coordinate trajectory: [{"x": m, "y": m, "yaw": rad?, "dwell": s?,
    #                               "name": str?}, ...] (1..50 entries)
    waypoints: Optional[List[Dict[str, Any]]] = None
    loop: bool = False           # repeat the route until cancelled


class RobotCmd(BaseModel):
    action: str  # "jog" | "ptz"
    jog: Optional[Dict[str, Any]] = None
    ptz: Optional[Dict[str, Any]] = None


class InjectCmd(BaseModel):
    type: str  # thermal|smoke|meter|intrusion|comm_loss
    point: Optional[str] = None
    params: Optional[Dict[str, Any]] = None
    duration: Optional[float] = None  # seconds


# --- helpers -------------------------------------------------------------------------

_POINT_ID_RE = re.compile(r"^P\d{2}$")  # inspection point ids look like P01
_DEBUG_ACTION_RE = re.compile(r"^[a-z_]{1,24}$")  # /sim/debug action words


def _load_scene() -> Optional[List[Dict[str, Any]]]:
    """Parse scene.yaml into a normalized point list; None when unusable."""
    try:
        with open(config.SCENE_FILE, "r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
    except (OSError, yaml.YAMLError) as exc:
        logger.warning("scene file unavailable (%s): %s", config.SCENE_FILE, exc)
        return None
    return _normalize_scene(data)


def _normalize_scene(data: Any) -> List[Dict[str, Any]]:
    """Accept points as a list of dicts or a mapping id -> dict."""
    if isinstance(data, dict):
        raw = data.get("points")
    elif isinstance(data, list):
        raw = data
    else:
        raw = None
    if raw is None:
        return []

    items: List[Dict[str, Any]] = []
    if isinstance(raw, dict):
        for key in sorted(raw.keys(), key=str):
            value = raw[key]
            if isinstance(value, dict):
                item = dict(value)
                item.setdefault("id", str(key))
                items.append(item)
    elif isinstance(raw, list):
        items = [p for p in raw if isinstance(p, dict)]

    points: List[Dict[str, Any]] = []
    for item in items:
        pid = str(item.get("id", "")).strip()
        if not pid:
            continue
        try:
            entry: Dict[str, Any] = {
                "id": pid,
                "x": float(item.get("x", 0.0)),
                "y": float(item.get("y", 0.0)),
                "yaw": float(item.get("yaw", 0.0)),
            }
        except (TypeError, ValueError):
            continue
        # keep extra scalar metadata (e.g. label) for the platform UI
        for key, value in item.items():
            if key not in entry and isinstance(value, (str, int, float, bool)):
                entry[key] = value
        points.append(entry)
    return points


def _validate_points(raw_points: List[str], scene: Optional[List[Dict[str, Any]]]) -> List[str]:
    """Normalize/dedupe requested points; raise 400 on anything unknown."""
    valid_ids = {p["id"] for p in scene} if scene else None
    points: List[str] = []
    seen = set()
    for value in raw_points:
        pid = str(value).strip().upper()
        if not pid:
            raise HTTPException(status_code=400, detail="empty point id in points")
        if valid_ids is not None and pid not in valid_ids:
            raise HTTPException(
                status_code=400,
                detail=f"unknown inspection point '{pid}' (see GET /api/v1/scene)",
            )
        if valid_ids is None and not _POINT_ID_RE.match(pid):
            raise HTTPException(
                status_code=400,
                detail=f"invalid point id '{pid}': expected format P01..P99",
            )
        if pid not in seen:
            seen.add(pid)
            points.append(pid)
    return points


def _require_numbers(mapping: Dict[str, Any], keys: List[str], context: str) -> None:
    for key in keys:
        value = mapping.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise HTTPException(
                status_code=400,
                detail=f"{context} requires numeric '{key}'",
            )


def _new_task_id() -> str:
    while True:  # 8 hex chars; regenerate on the rare collision
        task_id = uuid.uuid4().hex[:8]
        if store.get(task_id) is None:
            return task_id


# --- REST: tasks -----------------------------------------------------------------------

@app.post("/api/v1/tasks", status_code=202)
async def create_task(body: TaskCreate):
    """Create a task and publish task_start; returns 202 with task_id.

    Three task flavours (waypoints takes precedence):
      {"route": "full"}                     -> scene points P01..P10
      {"points": ["P01", ...]}              -> named scene points in order
      {"waypoints": [{"x", "y", ...}],      -> free-coordinate trajectory
        "loop": true}                          (repeats until cancelled)
    """
    scene = _load_scene()  # may be None -> permissive P01..P99 validation

    if body.route is not None and body.route != "full":
        raise HTTPException(status_code=400, detail="route must be 'full' when present")

    if body.waypoints:
        points, wps = _validate_waypoints(body.waypoints)
        cmd = {"action": "task_start", "task_id": None, "points": None,
               "waypoints": wps, "loop": bool(body.loop), "jog": None, "ptz": None}
    else:
        if body.route == "full":
            points = [p["id"] for p in (scene or config.DEFAULT_SCENE_POINTS)]
        elif body.points:
            points = _validate_points(body.points, scene)
        else:
            raise HTTPException(
                status_code=400,
                detail='body must contain "points", "route": "full" or "waypoints"',
            )
        if not points:
            raise HTTPException(status_code=400, detail="no valid inspection points given")
        cmd = {"action": "task_start", "task_id": None, "points": points,
               "waypoints": None, "loop": bool(body.loop), "jog": None, "ptz": None}

    task_id = _new_task_id()
    cmd["task_id"] = task_id
    store.create(task_id, points)
    if not mqttgw.publish(config.TOPIC_CMD, cmd):
        logger.warning("task_start queued while MQTT offline (task %s)", task_id)
    logger.info("task created %s points=%s loop=%s", task_id, points, bool(body.loop))
    return {"task_id": task_id, "points": points, "loop": bool(body.loop)}


def _validate_waypoints(raw: List[Dict[str, Any]]) -> tuple:
    """Validate free-coordinate waypoints -> (display_names, normalized).

    Limits: 1..50 entries; |x| <= 5.5, |y| <= 3.5 (room margin, rules.md B1);
    optional yaw (rad) and dwell (0..30 s); optional name.
    """
    if len(raw) > 50:
        raise HTTPException(status_code=400, detail="waypoints supports at most 50 entries")
    names: List[str] = []
    wps: List[Dict[str, Any]] = []
    for i, wp in enumerate(raw):
        if not isinstance(wp, dict):
            raise HTTPException(status_code=400, detail=f"waypoint {i} must be an object")
        try:
            x = float(wp.get("x"))
            y = float(wp.get("y"))
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail=f"waypoint {i}: x/y must be numbers")
        if abs(x) > 5.5 or abs(y) > 3.5:
            raise HTTPException(
                status_code=400,
                detail=f"waypoint {i}: x/y outside room margin (|x|<=5.5, |y|<=3.5)")
        yaw = wp.get("yaw")
        if yaw is not None:
            try:
                yaw = float(yaw)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail=f"waypoint {i}: yaw must be a number")
        dwell = wp.get("dwell")
        if dwell is not None:
            try:
                dwell = float(dwell)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail=f"waypoint {i}: dwell must be a number")
            if not 0.0 <= dwell <= 30.0:
                raise HTTPException(status_code=400, detail=f"waypoint {i}: dwell must be in [0, 30] s")
        name = str(wp.get("name") or f"WP{i + 1:02d}")
        names.append(name)
        out: Dict[str, Any] = {"x": x, "y": y}
        if yaw is not None:
            out["yaw"] = yaw
        if dwell is not None:
            out["dwell"] = dwell
        wps.append(out)
    if not names:
        raise HTTPException(status_code=400, detail="no valid waypoints given")
    return names, wps


@app.get("/api/v1/tasks")
async def list_tasks():
    tasks = store.list()
    return {"count": len(tasks), "tasks": tasks}


@app.get("/api/v1/tasks/{task_id}")
async def get_task(task_id: str):
    task = store.get(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"task '{task_id}' not found")
    return task


@app.delete("/api/v1/tasks/{task_id}", status_code=204)
async def cancel_task(task_id: str):
    """Cancel a task on the robot and remove it from the table."""
    if not store.delete(task_id):
        raise HTTPException(status_code=404, detail=f"task '{task_id}' not found")
    cmd = {"action": "task_cancel", "task_id": task_id, "points": None, "jog": None, "ptz": None}
    if not mqttgw.publish(config.TOPIC_CMD, cmd):
        logger.warning("task_cancel queued while MQTT offline (task %s)", task_id)
    logger.info("task cancelled %s", task_id)
    return None  # 204 No Content


# --- REST: robot / injector forwarding --------------------------------------------------

@app.post("/api/v1/robot/cmd", status_code=202)
async def robot_cmd(body: RobotCmd):
    """Validate a manual control command and forward it on the cmd topic."""
    if body.action == "jog":
        if not isinstance(body.jog, dict):
            raise HTTPException(
                status_code=400,
                detail='jog requires "jog": {"linear": <m/s>, "angular": <rad/s>}',
            )
        _require_numbers(body.jog, ["linear", "angular"], "jog")
        jog = {"linear": float(body.jog["linear"]), "angular": float(body.jog["angular"])}
        # Optional duration (seconds) must survive the hop: the controller
        # applies the twist until now + duration (default 1.0 s on its side).
        raw_duration = body.jog.get("duration")
        if raw_duration is not None:
            if (isinstance(raw_duration, bool)
                    or not isinstance(raw_duration, (int, float))
                    or not 0.05 <= float(raw_duration) <= 30.0):
                raise HTTPException(
                    status_code=400,
                    detail="jog.duration must be a number in [0.05, 30] seconds",
                )
            jog["duration"] = float(raw_duration)
        payload = {"action": "jog", "task_id": None, "points": None, "jog": jog, "ptz": None}
    elif body.action == "ptz":
        if not isinstance(body.ptz, dict):
            raise HTTPException(
                status_code=400,
                detail='ptz requires "ptz": {"yaw": <rad>, "pitch": <rad>}',
            )
        _require_numbers(body.ptz, ["yaw", "pitch"], "ptz")
        ptz = {"yaw": float(body.ptz["yaw"]), "pitch": float(body.ptz["pitch"])}
        if "zoom" in body.ptz and body.ptz["zoom"] is not None:
            _require_numbers(body.ptz, ["zoom"], "ptz")
            ptz["zoom"] = float(body.ptz["zoom"])
        payload = {"action": "ptz", "task_id": None, "points": None, "jog": None, "ptz": ptz}
    else:
        raise HTTPException(status_code=400, detail="action must be 'jog' or 'ptz'")

    mqttgw.publish(config.TOPIC_CMD, payload)
    logger.info("robot cmd forwarded: %s", payload["action"])
    return {"status": "forwarded", "cmd": payload}


@app.post("/api/v1/sim/inject", status_code=202)
async def sim_inject(body: InjectCmd):
    """Validate an anomaly injection and forward it to pt/sim/inject."""
    if body.type not in config.INJECT_TYPES:
        raise HTTPException(
            status_code=400,
            detail="type must be one of: " + ", ".join(config.INJECT_TYPES),
        )
    point: Optional[str] = None
    if body.point is not None:
        point = str(body.point).strip().upper()
        if not _POINT_ID_RE.match(point):
            raise HTTPException(
                status_code=400, detail="point must look like 'P01' (or be null)"
            )
    duration = body.duration if body.duration is not None else 10.0
    if isinstance(duration, bool) or not isinstance(duration, (int, float)) or duration <= 0:
        raise HTTPException(status_code=400, detail="duration must be a positive number of seconds")
    payload = {
        "type": body.type,
        "point": point,
        "params": body.params if isinstance(body.params, dict) else {},
        "duration": float(duration),
    }
    mqttgw.publish(config.TOPIC_SIM_INJECT, payload)
    logger.info("inject forwarded: %s@%s", body.type, point)
    return {"status": "forwarded", "inject": payload}


@app.post("/api/v1/debug", status_code=202)
async def debug_cmd(body: Dict[str, Any]):
    """Forward a debug action to pt/sim/debug (simulation tooling channel).

    Free-form JSON with a required 'action' word (snake_case). The sim-only
    sim_debug node handles teleport / spawn_obstacle / remove_obstacle /
    clear_obstacles / rescue (physics-safe placement + one-click recovery);
    clear_obstacles; waypoint_controller handles set_params / reset_params /
    estop. Deliberately NOT part of the platform contract (interface-spec):
    this is the console/debug surface, not a platform API.
    """
    action = body.get("action") if isinstance(body, dict) else None
    if not isinstance(action, str) or not _DEBUG_ACTION_RE.match(action):
        raise HTTPException(
            status_code=400,
            detail="body must be an object with 'action' (snake_case, <=24 chars)",
        )
    if len(json.dumps(body)) > 2000:
        raise HTTPException(status_code=400, detail="debug payload too large")
    mqttgw.publish(config.TOPIC_SIM_DEBUG, dict(body))
    logger.info("debug forwarded: %s", action)
    return {"status": "forwarded", "debug": dict(body)}


# --- REST: snapshot / scene / health ----------------------------------------------------

@app.get("/api/v1/snapshot")
async def snapshot(
    cam: str = Query(default="visible"),
    point: Optional[str] = Query(default=None),
):
    """Serve the latest snapshot written by sim-core into SNAP_DIR.

    When cam == 'visible' and a valid inspection point id (e.g. P01) is given,
    prefer the newest {point}_*.jpg snapshot file and fall back to latest_visible.jpg.
    """
    filename = config.SNAPSHOT_FILES.get(cam)
    if filename is None:
        raise HTTPException(status_code=400, detail="cam must be 'visible' or 'thermal'")
    snap_dir = Path(config.SNAP_DIR)
    path = snap_dir / filename
    if cam == "visible" and point is not None:
        pid = point.strip().upper()
        if not _POINT_ID_RE.match(pid):
            raise HTTPException(status_code=400, detail="point must look like 'P01'")
        matches = sorted(
            snap_dir.glob(f"{pid}_*.jpg"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if matches:
            path = matches[0]
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"snapshot not available: {path.name}")
    return FileResponse(
        path,
        media_type=config.SNAPSHOT_MEDIA_TYPES[cam],
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


@app.get("/api/v1/scene")
async def get_scene():
    scene = _load_scene()
    if scene is None:
        raise HTTPException(
            status_code=503,
            detail=f"scene file unavailable: {config.SCENE_FILE}",
        )
    return {"count": len(scene), "points": scene}


@app.get("/api/v1/health")
async def health():
    return {"status": "ok", "mqtt": bool(mqttgw.connected), "tasks": store.count()}


@app.get("/console", include_in_schema=False)
async def console_page():
    """Self-contained browser debug console (video, telemetry, control)."""
    html = Path(__file__).parent / "static" / "console.html"
    return FileResponse(html, media_type="text/html")


# --- WebSocket telemetry -----------------------------------------------------------------

@app.websocket("/ws/telemetry")
async def ws_telemetry(ws: WebSocket):
    """Telemetry stream: replay the last 50 envelopes, then live broadcast.

    Each message is an envelope: {"seq", "topic", "kind", "payload"} where
    payload is the original JSON body of the MQTT message.
    """
    await ws.accept()
    queue = mqttgw.register_ws()
    last_seq = -1
    try:
        for envelope in mqttgw.recent(config.WS_REPLAY_SIZE):
            last_seq = max(last_seq, envelope.get("seq", -1))
            await ws.send_text(json.dumps(envelope, ensure_ascii=False))
        while True:
            envelope = await queue.get()
            if envelope.get("seq", -1) <= last_seq:
                continue  # already covered by the replay, skip duplicates
            await ws.send_text(json.dumps(envelope, ensure_ascii=False))
    except (WebSocketDisconnect, RuntimeError, ConnectionError):
        pass
    finally:
        mqttgw.unregister_ws(queue)
        with suppress(Exception):
            await ws.close()
        logger.info("ws client disconnected (live queues left: %d)", mqttgw.ws_queue_count())


# Surface pydantic validation errors as plain 400 JSON (consistent error shape).
@app.exception_handler(RequestValidationError)
async def validation_handler(_, exc: RequestValidationError):
    return JSONResponse(status_code=400, content={"detail": exc.errors()})
