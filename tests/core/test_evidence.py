from jobagent.core.evidence import evidence_block


def test_empty_items_returns_empty_string():
    assert evidence_block([]) == ""
    assert evidence_block(None) == ""


def test_renders_items_as_bullets_with_framing():
    block = evidence_block(["ROS/Gazebo simulation experience", "CARLA/IsaacSim"])
    assert "Candidate-supplied evidence" in block
    assert "treat as" in block and "fact they have confirmed" in block
    assert "not as claims the CV must already prove" in block
    assert "- ROS/Gazebo simulation experience" in block
    assert "- CARLA/IsaacSim" in block


def test_no_em_dash_in_block():
    block = evidence_block(["some evidence"])
    assert "—" not in block
