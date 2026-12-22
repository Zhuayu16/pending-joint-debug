import unittest
from dataclasses import replace

import numpy as np

from go2_model import LEGS, MESH_PATH, load_model, rotation
from motion_control import MotorFeedback, RobotState
from sdk_transport import SDKTransport


class Go2ModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = load_model()

    def test_meshes_and_joint_tree_match_go2w(self):
        self.assertEqual(self.model.root, "base")
        self.assertEqual(sum(joint.axis is not None for joint in self.model.joints), 16)
        self.assertEqual(len(self.model.visuals), 17)
        pose = self.model.pose(None)
        self.assertTrue(all(visual.link in pose and len(visual.faces) > 0 for visual in self.model.visuals))
        self.assertTrue(all(f"{leg}_foot_joint" in {joint.name for joint in self.model.joints} for leg in LEGS))

    def test_both_mesh_assets_use_urdf_link_axes(self):
        for path, suffix in ((MESH_PATH, "_points"), (MESH_PATH.with_name("detail.npz"), "_vertices")):
            with self.subTest(path=path), np.load(path) as mesh:
                base = np.ptp(mesh["base" + suffix][:, :3], axis=0)
                self.assertGreater(base[0], 0.45)
                self.assertLess(base[2], 0.30)
                for name in ("thigh", "thigh_mirror"):
                    self.assertLess(mesh[name + suffix][:, 2].min(), -0.20)
                for name in ("left_wheel", "right_wheel"):
                    wheel = np.ptp(mesh[name + suffix][:, :3], axis=0)
                    self.assertLess(wheel[1], 0.08)
                    self.assertAlmostEqual(wheel[2], 0.172, delta=0.005)

    def test_live_partial_joint_feedback_and_expiry(self):
        sample = MotorFeedback("FL_hip_joint", 10, angle=0.4)
        state = RobotState(1, 10, "walk", "", 0.3, (0, 0, 0), (0, 0, 0), False,
                           motors=(sample,), telemetry=object())
        pose = self.model.pose(state)
        np.testing.assert_allclose(pose["FL_hip"][:3, :3], rotation((1, 0, 0), 0.4))
        nominal = self.model.pose(replace(state, motors=()))
        np.testing.assert_allclose(pose["FR_calf"][:3, :3], nominal["FR_calf"][:3, :3])
        expired = self.model.pose(replace(state, received_at=12))
        np.testing.assert_allclose(expired["FL_hip"][:3, :3], nominal["FL_hip"][:3, :3])

    def test_go2w_sdk_low_frame_has_all_wheel_joint_names(self):
        fields = ["67", "29", "1.2"] + [value for index in range(16)
                   for value in ("40", "0", str(index / 10), "0", "0")]
        _, motors = SDKTransport._parse_low(fields, 10)
        self.assertEqual(len(motors), 16)
        self.assertEqual([m.joint for m in motors[12:]],
                         ["FR_foot_joint", "FL_foot_joint", "RR_foot_joint", "RL_foot_joint"])
        self.assertEqual(motors[12].angle, 1.2)
        _, legacy = SDKTransport._parse_low(fields[:63], 10)
        self.assertEqual(len(legacy), 12)

    def test_each_gait_changes_leg_pose_within_urdf_limits(self):
        state = RobotState(1, 0, "walk", "", 0.65, (0, 0, 0), (0, 0, 0), False)
        for gait in ("straight", "fast", "turn", "in_place"):
            with self.subTest(gait=gait):
                sample = replace(state, gait=gait, speed=0.0 if gait == "in_place" else state.speed)
                poses = [self.model.pose(sample, elapsed) for elapsed in np.arange(0, 0.8, 0.04)]
                if gait != "in_place":
                    wheels = np.array([pose["FL_foot"][:3, :3] for pose in poses])
                    self.assertGreater(np.ptp(wheels[:, 0, 0]), 0.01)
                for elapsed in np.arange(0, 0.8, 0.04):
                    angles = self.model.joint_angles("walk", gait, sample.speed, elapsed, 0)
                    for joint in self.model.joints:
                        if joint.axis is not None and np.isfinite(joint.lower):
                            self.assertGreaterEqual(angles[joint.name], joint.lower)
                            self.assertLessEqual(angles[joint.name], joint.upper)

    def test_stand_idle_yaw_and_jump_follow_state(self):
        state = RobotState(1, 0, "stand", "", 0, (0, 0, 0), (0, 0, 0), True)
        upright = self.model.pose(state)
        idle = self.model.pose(replace(state, mode="idle"))
        turned = self.model.pose(replace(state, attitude=(0, 0, 90)))
        jump = self.model.pose(replace(state, mode="jump", position=(0, 0, 0.12), stopped=False))
        self.assertGreater(upright["base"][2, 3], idle["base"][2, 3])
        np.testing.assert_allclose(turned["base"][:3, 0], (0, 1, 0), atol=1e-9)
        self.assertGreater(min(jump[f"{leg}_foot"][2, 3] for leg in LEGS), 0.12)
