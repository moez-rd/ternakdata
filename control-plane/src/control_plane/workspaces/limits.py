from dataclasses import dataclass

# The longest path in a workspace.
MAX_PATH_BYTES = 1024


@dataclass(frozen=True)
class WorkspaceLimits:
    """From the settings WORKSPACE_MAX_FILE_SIZE, WORKSPACE_MAX_SIZE and
    WORKSPACE_MAX_PER_MEMBER."""

    max_file_size: int
    # The sum of the sizes of a workspace's files.
    max_size: int
    # How many workspaces a member may add to a project, private and shared together.
    max_per_member: int
