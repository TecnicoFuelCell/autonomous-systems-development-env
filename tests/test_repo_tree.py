from tfc_devenman import repo_tree
from tfc_devenman.runner import FakeRunner, Result

SIM_TREE = "\n".join([
    "040000 tree a1\t.github",
    "040000 tree a2\tros2_ws",
    "040000 tree a3\tros2_ws/src",
    "040000 tree a4\tros2_ws/src/sim",
    "100644 blob b1\tros2_ws/src/sim/package.xml",
    "040000 tree a5\tros2_ws/src/sim_bringup",
    "100644 blob b2\tros2_ws/src/sim_bringup/package.xml",
    "160000 commit c1\tros2_ws/src/core",
    "100644 blob b3\tREADME.md",
])

VEHICLE_TREE = "\n".join([
    "160000 commit c1\tcore",
    "040000 tree a1\tros2-vehicle",
    "040000 tree a2\tros2-vehicle/gps_pub",
    "100644 blob b1\tros2-vehicle/gps_pub/package.xml",
    "040000 tree a3\tros2-vehicle/imu_pub",
    "100644 blob b2\tros2-vehicle/imu_pub/package.xml",
    "040000 tree a4\tdocs",
])


def test_simulation_suggests_ros2_ws():
    suggested, others = repo_tree.candidates(repo_tree.parse_ls_tree(SIM_TREE))
    assert suggested == ["ros2_ws"]
    assert others[0] == "." and ".github" not in others and "ros2_ws/src/sim" in others


def test_vehicle_suggests_its_ros2_folder_without_a_src_folder():
    suggested, others = repo_tree.candidates(repo_tree.parse_ls_tree(VEHICLE_TREE))
    assert suggested == ["ros2-vehicle"]
    assert "." in others and "docs" in others


def test_packages_and_deep_folders_named_ros2_are_not_suggested():
    tree = repo_tree.parse_ls_tree("\n".join([
        "040000 tree a1\tros2_ws",
        "040000 tree a2\tros2_ws/ros2_bridge",         # a package inside the workspace
        "040000 tree a3\ttools",
        "040000 tree a4\ttools/ROS2-legacy",           # short and named ros2: another root
        "040000 tree a5\tthird_party/x/ros2_driver",  # too deep to be a workspace root
    ]))
    suggested, _ = repo_tree.candidates(tree)
    assert suggested == ["ros2_ws", "tools/ROS2-legacy"]


def test_no_ros2_folder_suggests_the_repository_root():
    suggested, others = repo_tree.candidates(repo_tree.parse_ls_tree("040000 tree a1\tdocs"))
    assert suggested == ["."] and others == ["docs"]


def test_read_branch_uses_a_tree_only_clone():
    r = FakeRunner()
    r.on(["git", "clone"], Result(0))
    r.on(["git", "-C"], Result(0, SIM_TREE))
    tree, err = repo_tree.read_branch(r, "git@github.com:T/sim.git", "main")
    assert err == "" and "ros2_ws" in tree.dirs
    clone = next(c for c in r.calls if c[:2] == ["git", "clone"])
    assert "--filter=blob:none" in clone and "--no-checkout" in clone and clone[clone.index("--branch") + 1] == "main"


def test_read_branch_reports_errors():
    r = FakeRunner().on(["git", "clone"], Result(128, "", "fatal: Remote branch nope not found"))
    tree, err = repo_tree.read_branch(r, "git@github.com:T/sim.git", "nope")
    assert tree is None and "not found" in err
