from dataclasses import dataclass


@dataclass(frozen=True)
class WorkspaceLimits:
    """From the settings WORKSPACE_MAX_FILE_SIZE and WORKSPACE_MAX_SIZE."""

    max_file_size: int
    # The sum of the sizes of a workspace's files.
    max_size: int
