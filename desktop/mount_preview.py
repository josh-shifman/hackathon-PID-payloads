"""Transient MuJoCo decorations for the desktop mount editor."""

import math

from robot_document import (
    CAMERA_HALF_DEPTH, TRANSDUCER_HALF_DEPTH, TRANSDUCER_RADIUS, TRANSDUCER_X, mount_axes,
)


def pick_surface(mj, model, data, scene, options, x, y, aspect, ignored_geoms):
    """Return a rigid geom's body, world-space contact point and outward normal."""
    import numpy as np

    eye, forward, up = np.empty((3, 3))
    mj.mjv_cameraInModel(eye, forward, up, scene)
    left_eye, right_eye = scene.camera[0], scene.camera[1]
    bottom = (left_eye.frustum_bottom + right_eye.frustum_bottom) / 2
    height = (left_eye.frustum_top + right_eye.frustum_top) / 2 - bottom
    center = (left_eye.frustum_center + right_eye.frustum_center) / 2
    half_width = (left_eye.frustum_width + right_eye.frustum_width) / 2 or aspect * height / 2
    right = np.cross(forward, up)
    offset = (center + (2 * x - 1) * half_width) * right
    offset += (bottom + y * height) * up
    if left_eye.orthographic:
        eye += offset
        ray = forward
    else:
        near = (left_eye.frustum_near + right_eye.frustum_near) / 2
        ray = forward * near + offset
    ray /= np.linalg.norm(ray)

    hit = np.empty(1, dtype=np.int32)
    normal = np.empty(3)
    args = (model, data, eye, ray, options.geomgroup, bool(options.flags[mj.mjtVisFlag.mjVIS_STATIC]),
            -1, hit, normal)
    distance = mj.mj_ray(*args)
    if distance >= 0 and hit[0] in ignored_geoms:
        # mj_ray skips transparent geoms. This synchronous lookup only masks
        # the app's own sensor visuals, then restores them before the next draw.
        material = model.geom_matid[ignored_geoms].copy()
        alpha = model.geom_rgba[ignored_geoms, 3].copy()
        try:
            model.geom_matid[ignored_geoms] = -1
            model.geom_rgba[ignored_geoms, 3] = 0
            distance = mj.mj_ray(*args)
        finally:
            model.geom_rgba[ignored_geoms, 3] = alpha
            model.geom_matid[ignored_geoms] = material
    if distance < 0:
        return None
    length = np.linalg.norm(normal)
    if not np.isfinite(length) or length < 1e-10:
        return None
    normal /= length
    if normal @ ray > 0:
        normal *= -1
    return int(model.geom_bodyid[hit[0]]), eye + distance * ray, normal


def snapped_pose(kind, point, normal, body_position, body_rotation):
    """Place the rear face at the contact point; store the optical origin."""
    direction = body_rotation.T @ normal
    depth = 2 * (TRANSDUCER_HALF_DEPTH if kind == "sensor" else CAMERA_HALF_DEPTH)
    xyz = body_rotation.T @ (point - body_position) + depth * direction
    horizontal = math.hypot(direction[0], direction[1])
    yaw = math.atan2(direction[1], direction[0]) if horizontal > 1e-10 else 0.0
    pitch = math.atan2(direction[2], horizontal)
    return [*xyz, math.degrees(yaw), math.degrees(pitch)]


def add_mount_preview(mj, scene, kind, origin, body_rotation, angles):
    import numpy as np

    forward, right, up = mount_axes(angles)
    direction = body_rotation @ forward
    green = np.array([0.20, 1.0, 0.47, 0.52], dtype=np.float32)
    bright = np.array([0.57, 1.0, 0.68, 0.88], dtype=np.float32)
    identity = np.eye(3)

    def shape(geom_type, size, pos, rotation, color):
        if scene.ngeom >= scene.maxgeom:
            return None
        geom = scene.geoms[scene.ngeom]
        mj.mjv_initGeom(geom, geom_type, np.asarray(size, dtype=float),
                        pos, rotation.flatten(), color)
        geom.category = mj.mjtCatBit.mjCAT_DECOR
        scene.ngeom += 1
        return geom

    def connector(geom_type, start, end, width):
        geom = shape(geom_type, (0, 0, 0), start, identity, bright)
        if geom is not None:
            mj.mjv_connector(geom, geom_type, width, start, end)

    types = mj.mjtGeom
    if kind == "sensor":
        # Match the compiled MJCF frame's zaxis, including its roll convention.
        quat, matrix = np.empty(4), np.empty(9)
        mj.mju_quatZ2Vec(quat, np.asarray(forward))
        mj.mju_quat2Mat(matrix, quat)
        rotation = body_rotation @ matrix.reshape(3, 3)
        for x in TRANSDUCER_X:
            pos = origin + rotation @ [x, 0, -TRANSDUCER_HALF_DEPTH]
            shape(types.mjGEOM_CYLINDER,
                  (TRANSDUCER_RADIUS, TRANSDUCER_HALF_DEPTH, 0), pos, rotation, green)
    else:
        # The camera is an optical frame. The box and rays indicate its view.
        horizontal, vertical = body_rotation @ right, body_rotation @ up
        rotation = np.column_stack((horizontal, vertical, -direction))
        shape(types.mjGEOM_BOX, (.011, .008, CAMERA_HALF_DEPTH),
              origin - CAMERA_HALF_DEPTH * direction, rotation, green)
        corners = [origin + .034 * direction + x * horizontal + y * vertical
                   for x, y in ((-.018, -.014), (.018, -.014), (.018, .014), (-.018, .014))]
        for i, corner in enumerate(corners):
            connector(types.mjGEOM_LINE, origin, corner, 1.5)
            connector(types.mjGEOM_LINE, corner, corners[(i + 1) % 4], 1.5)
    shape(types.mjGEOM_SPHERE, (.003, .003, .003), origin, identity, bright)
    connector(types.mjGEOM_ARROW, origin, origin + .045 * direction, .002)
